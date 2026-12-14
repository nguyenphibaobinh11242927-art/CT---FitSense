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


if __name__ == "__main__":
    unittest.main()
