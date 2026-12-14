"""Regression tests covering logic, UI, and UX fixes from the full web audit."""
from datetime import date, timedelta
from pathlib import Path
import unittest

from fastapi.testclient import TestClient

from backend.main import app
from backend.routers import auth
from backend.routers.progress import _demo_progress_records
from src.progress_analytics import build_progress_analytics, compute_personal_records


BASE_DIR = Path(__file__).resolve().parents[1]


class TestAuditFixesAnalyticsAndAuth(unittest.TestCase):
    def test_demo_history_calculates_real_plank_pr_and_plank_chart_series(self):
        workouts, _ = _demo_progress_records()
        ref = date.today()
        prs = compute_personal_records(workouts, reference_date=ref)
        self.assertEqual(prs["Plank Tĩnh"], "1p 0s")

        analytics = build_progress_analytics(workouts, timeframe="week", reference_date=ref)
        self.assertEqual(analytics["personal_records"]["Plank Tĩnh"], "1p 0s")
        # Multi-exercise sessions (600s, 840s) must plot actual Plank hold durations (30s, 60s), never total session durations.
        self.assertEqual(analytics["summary"]["best_plank_sec"], 60)
        self.assertEqual(analytics["plank_series"], [30, 0, 0, 60])

    def test_legacy_multi_exercise_plank_without_duration_uses_sub_reps(self):
        today = date(2026, 12, 14)
        history = [
            {
                "id": "legacy-w1",
                "actual_date": today.isoformat(),
                "exercise_id": "recovery_flow",
                "exercise_name": "Plank Tĩnh + Giãn cơ toàn thân",
                "reps": 105,
                "duration_sec": 780,
                "status": "completed",
                "exercises": [
                    {"id": "plank", "name": "Plank Tĩnh", "reps": 45},
                    {"id": "stretch", "name": "Giãn cơ toàn thân", "reps": 60},
                ],
            },
            {
                "id": "legacy-w2",
                "actual_date": (today - timedelta(days=1)).isoformat(),
                "exercise_id": "upper_flow",
                "exercise_name": "Hít đất + Plank",
                "reps": 40,
                "duration_sec": 500,
                "status": "completed",
                "exercises": [
                    {"id": "push_up", "name": "Standard Push-up", "reps": 40},
                ],
            },
        ]
        res = build_progress_analytics(history, timeframe="week", reference_date=today)
        self.assertEqual(res["personal_records"]["Plank Tĩnh"], "45s")
        self.assertEqual(res["plank_series"], [0, 45])

    def test_no_cookie_header_and_tab_logout_isolation(self):
        orig_tokens = dict(auth.SESSION_TOKENS)
        orig_current = dict(auth.CURRENT_SESSION)
        client_a = TestClient(app)
        client_b = TestClient(app)
        try:
            with auth._SESSION_LOCK:
                auth.SESSION_TOKENS.clear()
                auth.SESSION_TOKENS["tok-a"] = {"user_email": "demo@fitsense.vn", "is_logged_in": True}
                auth.SESSION_TOKENS["tok-b"] = {"user_email": "other@fitsense.vn", "is_logged_in": True}

            # Even if browser cookie jar holds a valid session cookie, a logged-out tab sending X-FitSense-No-Cookie: 1 stays logged out.
            client_a.cookies.set(auth.SESSION_COOKIE_NAME, "tok-a")
            me_blocked = client_a.get("/api/auth/me", headers={auth.NO_COOKIE_HEADER_NAME: "1"})
            self.assertEqual(me_blocked.status_code, 200)
            self.assertFalse(me_blocked.json()["is_logged_in"])

            # Logging out Tab A via X-FitSense-Session must NOT delete a cookie holding Tab B's token or revoke tok-b.
            client_b.cookies.set(auth.SESSION_COOKIE_NAME, "tok-b")
            logout_res = client_b.post("/api/auth/logout", headers={auth.SESSION_HEADER_NAME: "tok-a"})
            self.assertEqual(logout_res.status_code, 200)
            self.assertIn("tok-b", auth.SESSION_TOKENS)
            self.assertNotIn("tok-a", auth.SESSION_TOKENS)
            set_cookie_hdr = logout_res.headers.get("set-cookie", "")
            self.assertEqual(set_cookie_hdr, "")
        finally:
            with auth._SESSION_LOCK:
                auth.SESSION_TOKENS.clear()
                auth.SESSION_TOKENS.update(orig_tokens)
                auth.CURRENT_SESSION.clear()
                auth.CURRENT_SESSION.update(orig_current)


class TestAuditFixesFrontendContracts(unittest.TestCase):
    def test_css_and_html_layout_and_a11y_fixes(self):
        style_css = (BASE_DIR / "frontend" / "css" / "style.css").read_text(encoding="utf-8")
        workout_css = (BASE_DIR / "frontend" / "css" / "workout.css").read_text(encoding="utf-8")
        index_html = (BASE_DIR / "frontend" / "index.html").read_text(encoding="utf-8")

        self.assertIn(".stats-grid", style_css)
        self.assertIn(".stat-val", style_css)
        self.assertIn("top: 76px;", style_css)
        self.assertIn("body.view-workout-active .capy-speech-bubble", style_css)
        self.assertIn(".lib-card-header", style_css)
        self.assertIn("flex-wrap: wrap;", style_css)
        self.assertNotIn("@media (max-width: 760px)", style_css)

        self.assertIn("white-space: normal;", workout_css)
        self.assertNotIn("text-overflow: ellipsis;", workout_css.split(".camera-guide-item .guide-text strong", 1)[1].split("}", 1)[0])
        self.assertIn("max-height: calc(100% - 0.5rem);", workout_css)

        self.assertNotIn('<span class="modal-close-btn"', index_html)
        self.assertIn('<button type="button" class="modal-close-btn" aria-label="Đóng">', index_html)

    def test_views_preserve_full_day_and_timed_formatting(self):
        dashboard_js = (BASE_DIR / "frontend" / "js" / "views" / "dashboard.js").read_text(encoding="utf-8")
        planner_js = (BASE_DIR / "frontend" / "js" / "views" / "planner.js").read_text(encoding="utf-8")
        library_js = (BASE_DIR / "frontend" / "js" / "views" / "library.js").read_text(encoding="utf-8")
        toast_js = (BASE_DIR / "frontend" / "js" / "components" / "toast.js").read_text(encoding="utf-8")
        workout_js = (BASE_DIR / "frontend" / "js" / "views" / "workout.js").read_text(encoding="utf-8")
        app_js = (BASE_DIR / "frontend" / "js" / "app.js").read_text(encoding="utf-8")

        self.assertIn("startIndex: startIdx", dashboard_js)
        self.assertNotIn(".slice(Number(btn.dataset.exIndex) + 1)", dashboard_js)

        self.assertIn("startIndex: startIdx", planner_js)
        self.assertNotIn("activeDay.exercises.slice(Number(b.dataset.exIndex))", planner_js)

        self.assertNotIn('value="bar"', library_js)
        self.assertNotIn('data-diff="Advanced"', library_js)
        self.assertIn("formatMuscleLabel(", library_js)
        self.assertIn("formatEquipmentLabel(", library_js)
        self.assertIn("formatDescriptionText(", library_js)

        self.assertIn("hasLeadingIcon", toast_js)
        self.assertIn("manualBulkTouched", workout_js)
        self.assertIn("timedHoldSec", workout_js)
        self.assertIn("_openLocalGoogleChooserModal", app_js)
        self.assertIn("view-workout-active", app_js)
        self.assertIn("Chào mừng đến với FitSense", app_js)

        self.assertIn("DIFFICULTY_LABELS_VI[ex.difficulty]", planner_js)
        self.assertNotIn("${ex.difficulty || 'Beginner'}", planner_js)


class TestPostAuditBugfixes(unittest.TestCase):
    def test_evaluate_multi_exercise_session_does_not_append_flow_id(self):
        from copy import deepcopy
        from unittest.mock import patch
        from backend.routers import planner, progress

        client = TestClient(app)
        token = "tok-eval-no-ghost"
        email = "eval.noghost@fitsense.vn"
        history = [
            {
                "id": "w-01",
                "actual_date": date.today().isoformat(),
                "exercise_id": "lower_body_flow",
                "exercise_name": "Squat + Glute Bridge + Calf Raise",
                "reps": 40,
                "completed_reps": 40,
                "duration_sec": 600,
                "completion_rate": 100.0,
                "status": "completed",
                "exercises": [
                    {"id": "squat", "name": "Squat", "reps": 15},
                    {"id": "glute_bridge", "name": "Glute Bridge", "reps": 15},
                    {"id": "calf_raise", "name": "Calf Raise", "reps": 10},
                ],
            }
        ]
        evals = []
        with (
            patch.dict(auth.SESSION_TOKENS, {token: {"user_email": email, "is_logged_in": True}}),
            patch.object(progress, "_resolve_progress_lists_for_request", return_value=(email, history, evals, False)),
            patch.dict(planner.USER_SCHEDULES, {email: deepcopy(planner.DEFAULT_WEEKLY_SCHEDULE)}),
        ):
            res = client.post(
                "/api/progress/evaluate",
                headers={auth.SESSION_HEADER_NAME: token},
                json={"session_id": "w-01", "scope": "session", "rpe": 6, "soreness": [], "auto_apply": False},
            )
            self.assertEqual(res.status_code, 200, res.text)
            self.assertEqual(len(history[0]["exercises"]), 3)
            self.assertNotIn("lower_body_flow", [ex.get("id") for ex in history[0]["exercises"]])

    def test_planner_generate_uses_weekly_plan_schema_and_gemini_strips_dollar_schema(self):
        import json
        from copy import deepcopy
        from unittest.mock import Mock, patch
        from backend.routers import planner
        from src import local_ai
        from src.workout_planner import WEEKLY_PLAN_SCHEMA

        days = [{"day": d, "exercises": []} for d in range(1, 8)]
        days[0]["exercises"] = [{
            "exercise_id": "push_up", "sets": 3, "reps": 10, "hold_seconds": 0, "rest_seconds": 60,
            "alternative": None,
        }]
        client = TestClient(app)
        email = "schema.check@fitsense.vn"
        token = "tok-schema-check"
        captured = {}

        def fake_complete(prompt, **kwargs):
            captured.update(kwargs)
            return json.dumps({"goal": "endurance", "days": days})

        with (
            patch.dict(auth.SESSION_TOKENS, {token: {"user_email": email, "is_logged_in": True}}),
            patch.dict(planner.USER_SCHEDULES, {email: deepcopy(planner.DEFAULT_WEEKLY_SCHEDULE)}),
            patch.object(planner, "load_profile", return_value={"goal": "Sức bền", "fitness_level": "Beginner", "restrictions": [], "equipment": []}),
            patch.object(planner, "complete_with_ollama", side_effect=fake_complete),
        ):
            res = client.post("/api/planner/generate", headers={auth.SESSION_HEADER_NAME: token}, json={"goal": "Sức bền", "use_ai": True})
            self.assertEqual(res.status_code, 200, res.text)
            self.assertEqual(captured.get("response_schema"), WEEKLY_PLAN_SCHEMA)

        ok_resp = Mock(status_code=200, json=lambda: {"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]})
        post_mock = Mock(return_value=ok_resp)
        with patch.dict("os.environ", {"AI_PROVIDER": "gemini", "GEMINI_API_KEY": "fake-key"}), patch.object(local_ai.requests, "post", post_mock):
            local_ai.complete_with_gemini("hello", response_schema=WEEKLY_PLAN_SCHEMA)
            sent_schema = post_mock.call_args.kwargs["json"]["generationConfig"]["responseJsonSchema"]
            self.assertNotIn("$schema", sent_schema)
            self.assertEqual(sent_schema["required"], ["goal", "days"])


if __name__ == "__main__":
    unittest.main()
