"""Tests for float completion_rate precision in EvaluationSubmitRequest and /api/progress/evaluate."""

import unittest

from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.main import app
from backend.schemas import EvaluationSubmitRequest
import backend.routers.auth as auth_mod
import backend.routers.planner as planner_mod
import backend.routers.progress as progress_mod


class TestEvaluationFloatPrecision(unittest.TestCase):
    def setUp(self):
        progress_mod.reset_progress_state()
        planner_mod.USER_SCHEDULES.clear()
        planner_mod.USER_WEEK_NUMBERS.clear()
        auth_mod.CURRENT_SESSION["user_email"] = None
        auth_mod.CURRENT_SESSION["is_logged_in"] = False
        self.client = TestClient(app)

    def tearDown(self):
        progress_mod.reset_progress_state()
        planner_mod.USER_SCHEDULES.clear()
        planner_mod.USER_WEEK_NUMBERS.clear()
        auth_mod.CURRENT_SESSION["user_email"] = None
        auth_mod.CURRENT_SESSION["is_logged_in"] = False

    def test_schema_accepts_float_and_rejects_invalid_values(self):
        for valid in (0, 49.6, 69.696969, 85.7, 100):
            req = EvaluationSubmitRequest(completion_rate=valid)
            self.assertEqual(req.completion_rate, float(valid))

        for invalid in (True, False, float("nan"), float("inf"), -0.1, 100.1):
            with self.assertRaises(ValidationError):
                EvaluationSubmitRequest(completion_rate=invalid)

    def test_evaluate_preserves_deload_and_streak_thresholds(self):
        res_deload = self.client.post("/api/progress/evaluate", json={
            "session_id": "float-deload",
            "completion_rate": 69.697,
            "rpe": 7,
            "duration_sec": 120,
            "auto_apply": False,
        })
        self.assertEqual(res_deload.status_code, 200)
        ev_deload = res_deload.json()["evaluation"]
        self.assertAlmostEqual(ev_deload["completion_rate"], 69.697)
        self.assertEqual(ev_deload["recommendation"]["strategy"], "deload")
        self.assertEqual(ev_deload["recommendation"]["multiplier"], 0.85)

        res_minor = self.client.post("/api/progress/evaluate", json={
            "session_id": "exact-70",
            "completion_rate": 70.0,
            "rpe": 7,
            "duration_sec": 120,
            "auto_apply": False,
        })
        self.assertEqual(res_minor.status_code, 200)
        self.assertEqual(res_minor.json()["evaluation"]["recommendation"]["strategy"], "minor_deload")

        progress_mod.reset_progress_state()
        res_streak = self.client.post("/api/progress/evaluate", json={
            "session_id": "float-below-50",
            "completion_rate": 49.6,
            "rpe": 6,
            "duration_sec": 120,
            "auto_apply": False,
        })
        self.assertEqual(res_streak.status_code, 200)
        self.assertFalse(progress_mod.HAS_WORKED_OUT_TODAY)
