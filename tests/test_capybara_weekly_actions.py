import tempfile
import unittest
from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from backend import weekly_action_storage
from src.adaptive_weekly_plan import DAYS
from src.capybara_actions import (
    ActionError,
    apply_instant_deload,
    move_workout_day,
    swap_exercise_for_injury,
)
from src.exercise_library import load_catalog


class TestWeeklyActions(unittest.TestCase):
    def setUp(self):
        self.catalog = load_catalog()
        self.plan = [
            {"day": day, "is_rest": i != 2, "exercises": []}
            for i, day in enumerate(DAYS)
        ]
        self.plan[2]["exercises"] = [{"id": "squat", "name": "Squat", "sets": 3, "reps": 10}]

    def test_knee_swap_uses_catalog_and_preserves_original(self):
        updated, changes = swap_exercise_for_injury(self.plan, "knee", self.catalog, 2, {"mat"})
        self.assertEqual(updated[2]["exercises"][0]["id"], "glute_bridge")
        self.assertEqual(changes[0]["status"], "replaced")
        self.assertEqual(self.plan[2]["exercises"][0]["id"], "squat")

    def test_unknown_exercise_is_paused(self):
        self.plan[2]["exercises"][0]["id"] = "unknown-custom-exercise"
        updated, changes = swap_exercise_for_injury(self.plan, "knee", self.catalog, 2, {"mat"})
        self.assertTrue(updated[2]["exercises"][0]["paused"])
        self.assertEqual(changes[0]["status"], "paused")

    def test_excludes_past_and_active_workouts(self):
        unchanged, changes = swap_exercise_for_injury(self.plan, "knee", self.catalog, 3, {"mat"})
        self.assertEqual(unchanged, self.plan)
        self.assertEqual(changes, [])
        self.plan[2]["workout_status"] = "in_progress"
        unchanged, changes = swap_exercise_for_injury(self.plan, "knee", self.catalog, 2, {"mat"})
        self.assertEqual(unchanged, self.plan)
        self.assertEqual(changes, [])

    def test_moves_wednesday_to_thursday(self):
        updated, changes = move_workout_day(self.plan, DAYS[2], DAYS[3])
        self.assertEqual([day["day"] for day in updated], DAYS)
        self.assertTrue(updated[2]["is_rest"])
        self.assertEqual(updated[3]["exercises"], self.plan[2]["exercises"])
        self.assertEqual(len(changes), 2)

    def test_cannot_move_a_completed_workout(self):
        self.plan[2]["is_completed"] = True
        original = deepcopy(self.plan)
        with self.assertRaises(ActionError):
            move_workout_day(self.plan, DAYS[2], DAYS[3])
        self.assertEqual(self.plan, original)

    def test_requested_deload_percentage_applies_only_once(self):
        updated, changes = apply_instant_deload(self.plan, 2, 0.20)
        self.assertEqual(updated[2]["exercises"][0]["reps"], 8)
        self.assertEqual(len(changes), 1)
        self.assertEqual(apply_instant_deload(updated, 2, 0.20), (updated, []))

    def test_deload_rejects_invalid_percentages(self):
        for percent in (None, -0.5, 0.01, 0.95, float("nan")):
            with self.subTest(percent=percent), self.assertRaises(ActionError):
                apply_instant_deload(self.plan, 2, percent)

    def test_deload_preserves_paused_custom_exercises(self):
        self.plan[2]["exercises"] = [{"reps": 10, "paused": True}, {"reps": "10-12"}]
        self.assertEqual(apply_instant_deload(self.plan, 2, 0.30), (self.plan, []))

    def test_storage_is_per_user_and_per_week(self):
        today = date(2026, 11, 25)
        with tempfile.TemporaryDirectory() as directory, patch.object(weekly_action_storage, "STORE", Path(directory)):
            weekly_action_storage.save_plan("A@example.test", self.plan, today)
            self.assertEqual(weekly_action_storage.read_plan("a@example.test", today), self.plan)
            self.assertIsNone(weekly_action_storage.read_plan("b@example.test", today))
            self.assertIsNone(weekly_action_storage.read_plan("a@example.test", today + timedelta(days=7)))

    def test_failed_save_preserves_previous_plan(self):
        today = date(2026, 11, 25)
        with tempfile.TemporaryDirectory() as directory, patch.object(weekly_action_storage, "STORE", Path(directory)):
            weekly_action_storage.save_plan("a@example.test", self.plan, today)
            changed, _ = move_workout_day(self.plan, DAYS[2], DAYS[3])
            with patch.object(weekly_action_storage.os, "replace", side_effect=OSError):
                with self.assertRaises(OSError):
                    weekly_action_storage.save_plan("a@example.test", changed, today)
            self.assertEqual(weekly_action_storage.read_plan("a@example.test", today), self.plan)
            self.assertEqual(len(list(Path(directory).iterdir())), 1)

    def test_knee_swap_avoids_same_day_duplicate(self):
        self.plan[2]["exercises"] = [
            {"id": "squat", "name": "Squat", "sets": 3, "reps": 10},
            {"id": "glute_bridge", "name": "Glute Bridge", "sets": 3, "reps": 12},
            {"id": "calf_raise", "name": "Calf Raise", "sets": 3, "reps": 15},
        ]
        updated, changes = swap_exercise_for_injury(self.plan, "knee", self.catalog, 2, {"mat"})
        day_ids = [ex["id"] for ex in updated[2]["exercises"]]
        self.assertEqual(changes[0]["status"], "replaced")
        self.assertNotEqual(day_ids[0], "glute_bridge")
        self.assertEqual(len(day_ids), len(set(day_ids)))
