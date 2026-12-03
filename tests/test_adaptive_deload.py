"""Unit tests for adaptive deload recommendations and minimum workout streaks."""

from copy import deepcopy
from datetime import date, datetime, timedelta
import math
import unittest

from src.adaptive_deload import (
    adjust_exercises_for_strategy,
    apply_deload_to_exercises,
    compute_adaptive_adjustment,
    compute_completion_ratio,
    evaluate_adaptive_deload,
    evaluate_minimum_streak,
    evaluate_post_workout,
    find_next_matching_session,
)


class CompletionRatioTests(unittest.TestCase):
    def test_completion_ratio_clamps_and_requires_positive_plan(self):
        self.assertEqual(compute_completion_ratio(5, 10), 0.5)
        self.assertEqual(compute_completion_ratio(0, 10), 0.0)
        self.assertEqual(compute_completion_ratio(12, 10), 1.0)
        with self.assertRaises(ValueError):
            compute_completion_ratio(1, 0)

    def test_completion_ratio_rejects_invalid_numeric_inputs(self):
        for actual, planned in ((-1, 10), (1, -10), (math.inf, 10), (1, math.nan), (True, 10)):
            with self.subTest(actual=actual, planned=planned):
                with self.assertRaises((TypeError, ValueError)):
                    compute_completion_ratio(actual, planned)


class AdaptiveDeloadTests(unittest.TestCase):
    def test_thresholds_are_strict_and_rpe_is_inclusive(self):
        exercises = [{"name": "Squat", "reps": 12}]
        below_threshold = evaluate_adaptive_deload(0.69, 8.9, exercises)
        at_threshold = evaluate_adaptive_deload(0.70, 8, exercises)
        high_rpe = evaluate_adaptive_deload(0.70, 9, exercises)

        self.assertTrue(below_threshold["should_deload"])
        self.assertEqual(below_threshold["factor"], 0.85)
        self.assertEqual(below_threshold["reasons"], ["completion_below_70_percent"])
        self.assertFalse(at_threshold["should_deload"])
        self.assertEqual(at_threshold["factor"], 1.0)
        self.assertEqual(high_rpe["reasons"], ["rpe_at_least_9"])

    def test_core_strategy_thresholds_and_rpe_validation(self):
        cases = (
            (0.69, 7, "deload"),
            (0.70, 9, "deload"),
            (0.70, 8, "minor_deload"),
            (0.90, 6, "overload"),
            (0.90, 7, "maintenance"),
        )
        for ratio, rpe, strategy in cases:
            with self.subTest(ratio=ratio, rpe=rpe):
                self.assertEqual(
                    compute_adaptive_adjustment(ratio, rpe)["strategy"],
                    strategy,
                )
        for rpe in (None, True, 0, 11, 5.5):
            with self.subTest(rpe=rpe):
                with self.assertRaises((TypeError, ValueError)):
                    compute_adaptive_adjustment(0.8, rpe)

    def test_deload_scales_supported_load_fields_without_mutation(self):
        exercises = [{
            "name": "Weighted hold",
            "weight_kg": 10.1,
            "reps": 12,
            "target_reps": 1,
            "duration_sec": 10,
            "hold_sec": 5,
            "hold_seconds": 6,
            "metadata": {"source": "plan"},
        }]
        original = deepcopy(exercises)

        adjusted = apply_deload_to_exercises(exercises)

        self.assertEqual(exercises, original)
        self.assertIsNot(adjusted, exercises)
        self.assertIsNot(adjusted[0], exercises[0])
        self.assertEqual(adjusted[0]["weight_kg"], 8.5)
        self.assertEqual(adjusted[0]["reps"], 10)
        self.assertEqual(adjusted[0]["target_reps"], 1)
        self.assertEqual(adjusted[0]["duration_sec"], 9)
        self.assertEqual(adjusted[0]["hold_sec"], 5)
        self.assertEqual(adjusted[0]["hold_seconds"], 5)

    def test_string_reps_duration_and_rest_are_adjusted_consistently(self):
        exercises = [
            {"reps": "12", "rest_sec": 60},
            {"reps": "45s", "rest_sec": 90},
            {"reps": 4, "rest_sec": 30},
            {"reps": "10-12", "rest_seconds": 30},
            {"reps": 0, "hold_seconds": 3},
        ]
        adjusted = apply_deload_to_exercises(exercises)
        self.assertEqual(
            [exercise["reps"] for exercise in adjusted],
            ["10", "38s", 3, "9-10", 0],
        )
        self.assertEqual([exercise["rest_sec"] for exercise in adjusted[:3]], [75, 105, 45])
        self.assertEqual(adjusted[3]["rest_seconds"], 45)
        self.assertNotIn("rest_sec", adjusted[3])
        self.assertEqual(adjusted[4]["hold_seconds"], 3)

    def test_none_and_unrecognized_planner_fields_are_preserved_without_crashing(self):
        exercises = [
            {
                "reps": "12/hiệp",
                "target_reps": "30-45s",
                "hold_seconds": None,
                "rest_sec": None,
            },
            {"reps": "30 giây", "duration_sec": None, "rest_seconds": None},
            {"reps": None, "weight_kg": None, "hold_sec": None},
        ]

        adjusted = apply_deload_to_exercises(exercises)

        self.assertEqual(adjusted[0]["reps"], "12/hiệp")
        self.assertEqual(adjusted[0]["target_reps"], "30-45s")
        self.assertIsNone(adjusted[0]["hold_seconds"])
        self.assertEqual(adjusted[0]["rest_sec"], 75)
        self.assertEqual(adjusted[1]["reps"], "30 giây")
        self.assertIsNone(adjusted[1]["duration_sec"])
        self.assertEqual(adjusted[1]["rest_seconds"], 75)
        self.assertIsNone(adjusted[2]["reps"])
        self.assertIsNone(adjusted[2]["weight_kg"])

    def test_half_up_rounding_and_minor_deload_preserve_low_rep_floor(self):
        self.assertEqual(
            adjust_exercises_for_strategy([{"reps": 10}], "deload", 0.85)[0]["reps"],
            9,
        )
        self.assertEqual(
            adjust_exercises_for_strategy([{"reps": 4}], "deload", 0.85)[0]["reps"],
            3,
        )

    def test_non_deload_proposal_returns_an_independent_copy(self):
        exercises = [{"name": "Push-up", "reps": 10, "metadata": {"tags": ["push"]}}]
        proposal = evaluate_adaptive_deload(0.70, 8, exercises)

        proposal["adjusted_exercises"][0]["metadata"]["tags"].append("changed")

        self.assertEqual(exercises[0]["metadata"]["tags"], ["push"])
        self.assertFalse(proposal["should_deload"])
        self.assertEqual(proposal["reasons"], [])

    def test_deload_rejects_invalid_inputs_and_exercise_fields(self):
        for ratio, rpe in ((-0.1, 5), (1.1, 5), (0.5, 0), (0.5, 11), (math.nan, 5)):
            with self.subTest(ratio=ratio, rpe=rpe):
                with self.assertRaises((TypeError, ValueError)):
                    evaluate_adaptive_deload(ratio, rpe, [])
        for exercises in (
            [None],
            [{"reps": True}],
            [{"reps": "12-10"}],
            [{"weight_kg": math.inf}],
            [{"hold_sec": -1}],
        ):
            with self.subTest(exercises=exercises):
                with self.assertRaises((TypeError, ValueError)):
                    apply_deload_to_exercises(exercises)


class MinimumStreakTests(unittest.TestCase):
    def test_completion_and_active_time_qualify_at_required_boundaries(self):
        day = date(2026, 11, 30)
        self.assertTrue(evaluate_minimum_streak(
            0.50, 0, 0, None, day, completed_reps=1, status="completed"
        )["qualified"])
        self.assertTrue(evaluate_minimum_streak(
            0.49, 10, 0, None, day, completed_reps=1, status="completed"
        )["qualified"])
        self.assertTrue(evaluate_minimum_streak(
            0.49, 601 / 60, 0, None, day, completed_reps=1, status="completed"
        )["qualified"])
        self.assertFalse(evaluate_minimum_streak(
            0.49, 9.99, 0, None, day, completed_reps=1, status="completed"
        )["qualified"])
        self.assertFalse(evaluate_minimum_streak(
            0.50, 10, 0, None, day, completed_reps=0, status="completed"
        )["qualified"])
        self.assertFalse(evaluate_minimum_streak(
            0.50, 10, 0, None, day, completed_reps=1, status="abandoned"
        )["qualified"])

    def test_first_day_same_day_and_consecutive_day(self):
        day = date(2026, 11, 30)
        first = evaluate_minimum_streak(0.50, 0, 0, None, day, completed_reps=1, status="completed")
        repeated = evaluate_minimum_streak(0.50, 0, 3, day, day, completed_reps=1, status="completed")
        consecutive = evaluate_minimum_streak(
            0.50, 0, 3, day, day + timedelta(days=1), completed_reps=1, status="completed"
        )

        self.assertEqual(first["new_streak"], 1)
        self.assertEqual(repeated["new_streak"], 3)
        self.assertEqual(repeated["status"], "already_qualified_today")
        self.assertEqual(consecutive["new_streak"], 4)

    def test_gaps_restart_or_expire_streak_without_qualifying(self):
        day = date(2026, 11, 30)
        restarted = evaluate_minimum_streak(
            0.50, 0, 6, day, day + timedelta(days=2), completed_reps=1, status="completed"
        )
        expired = evaluate_minimum_streak(
            0.49, 0, 6, day, day + timedelta(days=2), completed_reps=1, status="completed"
        )
        retained = evaluate_minimum_streak(
            0.49, 0, 6, day, day + timedelta(days=1), completed_reps=1, status="completed"
        )

        self.assertEqual(restarted["new_streak"], 1)
        self.assertEqual(restarted["status"], "streak_restarted")
        self.assertEqual(expired["new_streak"], 0)
        self.assertEqual(expired["last_qualified_date"], day)
        self.assertEqual(retained["new_streak"], 6)

    def test_scheduled_rest_days_preserve_streak_but_missed_workout_days_restart(self):
        day = date(2026, 11, 30)
        next_workout = day + timedelta(days=3)
        rest_days = {day + timedelta(days=1), day + timedelta(days=2)}

        preserved = evaluate_minimum_streak(
            0.50,
            0,
            4,
            day,
            next_workout,
            completed_reps=1,
            status="completed",
            scheduled_rest_days=rest_days,
        )
        restarted = evaluate_minimum_streak(
            0.50,
            0,
            4,
            day,
            next_workout,
            completed_reps=1,
            status="completed",
            scheduled_rest_days={day + timedelta(days=1)},
        )

        self.assertEqual(preserved["new_streak"], 5)
        self.assertEqual(preserved["status"], "streak_extended")
        self.assertEqual(restarted["new_streak"], 1)
        self.assertEqual(restarted["status"], "streak_restarted")

    def test_streak_rejects_invalid_dates_counts_and_ranges(self):
        day = date(2026, 11, 30)
        invalid_cases = (
            ((1.1, 0, 0, None, day), {"completed_reps": 1, "status": "completed"}),
            ((0.5, -1, 0, None, day), {"completed_reps": 1, "status": "completed"}),
            ((0.5, 0, -1, None, day), {"completed_reps": 1, "status": "completed"}),
            ((0.5, 0, True, None, day), {"completed_reps": 1, "status": "completed"}),
            ((0.5, 0, 0, day + timedelta(days=1), day), {"completed_reps": 1, "status": "completed"}),
            ((0.5, 0, 0, None, datetime(2026, 11, 30)), {"completed_reps": 1, "status": "completed"}),
            ((0.5, 0, 0, None, day), {"completed_reps": 1, "status": "invalid"}),
        )
        for args, kwargs in invalid_cases:
            with self.subTest(args=args):
                with self.assertRaises((TypeError, ValueError)):
                    evaluate_minimum_streak(*args, **kwargs)


class PostWorkoutEvaluationTests(unittest.TestCase):
    def test_combined_evaluation_returns_expected_proposal_and_streak(self):
        day = date(2026, 11, 30)
        exercises = [{"name": "Squat", "reps": 10}]

        result = evaluate_post_workout(
            actual_volume=6,
            planned_volume=10,
            rpe=9,
            active_minutes=10,
            current_streak=2,
            last_qualified_date=day - timedelta(days=1),
            current_date=day,
            exercises=exercises,
            completed_reps=10,
            status="completed",
        )

        self.assertEqual(result["completion_ratio"], 0.6)
        self.assertEqual(
            result["deload_proposal"]["reasons"],
            ["completion_below_70_percent", "rpe_at_least_9"],
        )
        self.assertTrue(result["streak_result"]["qualified"])
        self.assertEqual(result["streak_result"]["new_streak"], 3)
        self.assertEqual(exercises[0]["reps"], 10)


class NextMatchingSessionTests(unittest.TestCase):
    def test_selects_only_next_matching_muscle_day_and_wraps_week(self):
        schedule = [
            {"day": "Thứ 2", "exercises": [{"id": "push_up", "primary_muscle": "Chest", "reps": "12"}]},
            {"day": "Thứ 4", "exercises": [
                {"id": "push_up", "primary_muscle": "Chest", "reps": "12"},
                {"id": "squat", "primary_muscle": "Quads", "reps": "10"},
            ]},
            {"day": "Thứ 6", "exercises": [{"id": "squat", "primary_muscle": "Quads", "reps": "10"}]},
        ]
        target = find_next_matching_session(
            schedule, [{"id": "push_up", "primary_muscle": "Chest"}], date(2026, 12, 2)
        )
        self.assertEqual(target, (0, [0]))

    def test_selects_next_day_by_muscle_group_not_only_exercise_id(self):
        schedule = [
            {"day": "Thứ 5", "is_rest": True, "exercises": []},
            {"day": "Thứ 6", "is_rest": False, "exercises": [
                {"id": "dumbbell_press", "primary_muscle": "Cơ ngực (Chest)", "reps": "12"},
                {"id": "squat", "primary_muscle": "Quads", "reps": "10"},
            ]},
        ]
        target = find_next_matching_session(
            schedule,
            [{"id": "push_up", "primary_muscle": "Cơ ngực (Chest)"}],
            date(2026, 12, 2),
        )
        self.assertEqual(target, (1, [0]))

    def test_exact_exercise_id_is_preferred_over_earlier_same_muscle_exercise(self):
        schedule = [
            {
                "day": "Thứ 3",
                "exercises": [{"id": "dumbbell_press", "primary_muscle": "Chest"}],
            },
            {
                "day": "Thứ 4",
                "exercises": [{"id": "push_up", "primary_muscle": "Chest"}],
            },
        ]
        target = find_next_matching_session(
            schedule,
            [{"id": "push_up", "primary_muscle": "Chest"}],
            date(2026, 11, 30),
        )
        self.assertEqual(target, (1, [0]))

    def test_secondary_muscle_does_not_match_when_primary_muscle_is_different(self):
        schedule = [
            {
                "day": "Thứ 3",
                "exercises": [{
                    "id": "mountain_climber",
                    "primary_muscle": "Core",
                    "secondary_muscle": "Chest",
                }],
            },
            {
                "day": "Thứ 4",
                "exercises": [{
                    "id": "dumbbell_press",
                    "primary_muscle": "Chest",
                    "secondary_muscle": "Triceps",
                }],
            },
        ]
        target = find_next_matching_session(
            schedule,
            [{"id": "push_up", "primary_muscle": "Chest"}],
            date(2026, 11, 30),
        )
        self.assertEqual(target, (1, [0]))

    def test_quads_deload_does_not_match_friday_cardio_by_secondary_muscle(self):
        schedule = [
            {
                "day": "Thứ 3",
                "exercises": [{
                    "id": "jumping_jack",
                    "primary_muscle": "Cardio",
                    "secondary_muscle": "Quads",
                }],
            },
            {
                "day": "Thứ 5",
                "exercises": [{"id": "leg_press", "primary_muscle": "Quads"}],
            },
        ]
        target = find_next_matching_session(
            schedule,
            [{"id": "squat", "primary_muscle": "Quads"}],
            date(2026, 11, 30),
        )
        self.assertEqual(target, (1, [0]))


if __name__ == "__main__":
    unittest.main()
