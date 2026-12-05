"""Pure helpers for adaptive deload recommendations and minimum workout streaks."""

from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import math
import re
from typing import TypedDict


DELOAD_FACTOR = 0.85
DELOAD_COMPLETION_THRESHOLD = 0.70
MINOR_DELOAD_FACTOR = 0.95
OVERLOAD_FACTOR = 1.10
MINOR_DELOAD_REP_DELTA = -1
DELOAD_REP_DELTA = -2
OVERLOAD_REP_DELTA = 2
MINIMUM_STREAK_COMPLETION_THRESHOLD = 0.50
MINIMUM_ACTIVE_MINUTES = 10.0


class Exercise(TypedDict, total=False):
    """Exercise fields whose loads can be adapted for the next workout."""

    weight_kg: float
    reps: int | str
    target_reps: int | str
    duration_sec: int
    hold_sec: int
    hold_seconds: int
    rest_sec: int
    rest_seconds: int


class AdaptiveStrategy(TypedDict):
    strategy: str
    multiplier: float
    rep_delta: int


class DeloadProposal(TypedDict):
    should_deload: bool
    factor: float
    reasons: list[str]
    adjusted_exercises: list[Exercise]


class StreakResult(TypedDict):
    qualified: bool
    new_streak: int
    last_qualified_date: date | None
    status: str


class PostWorkoutEvaluation(TypedDict):
    completion_ratio: float
    strategy: AdaptiveStrategy
    deload_proposal: DeloadProposal
    streak_result: StreakResult


def _finite_number(value: object, name: str) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a finite number.")
    try:
        finite = math.isfinite(value)
    except OverflowError as exc:
        raise ValueError(f"{name} must be a finite number.") from exc
    if not finite:
        raise ValueError(f"{name} must be a finite number.")
    return value


def _bounded_number(
    value: object,
    name: str,
    *,
    minimum: float,
    maximum: float | None = None,
) -> int | float:
    number = _finite_number(value, name)
    if number < minimum or (maximum is not None and number > maximum):
        bounds = f"[{minimum}, {maximum}]" if maximum is not None else f">= {minimum}"
        raise ValueError(f"{name} must be in {bounds}.")
    return number


def _validate_exercises(exercises: list[Exercise]) -> None:
    if not isinstance(exercises, list):
        raise TypeError("exercises must be a list.")
    for index, exercise in enumerate(exercises):
        if not isinstance(exercise, dict):
            raise TypeError(f"exercises[{index}] must be a dictionary.")
        for field in ("weight_kg",):
            if field in exercise and exercise[field] is not None:
                _bounded_number(exercise[field], f"exercises[{index}].{field}", minimum=0)
        for field in ("reps", "target_reps"):
            if field not in exercise or exercise[field] is None:
                continue
            _parse_reps_value(exercise[field], f"exercises[{index}].{field}")
        for field in ("duration_sec", "hold_sec", "hold_seconds", "rest_sec", "rest_seconds"):
            if field not in exercise or exercise[field] is None:
                continue
            value = exercise[field]
            if type(value) is not int:
                raise TypeError(f"exercises[{index}].{field} must be an integer.")
            if value < 0:
                raise ValueError(f"exercises[{index}].{field} must be >= 0.")


_DURATION_RE = re.compile(r"^(\s*)(\d+)(\s*)(s|sec|secs|second|seconds)(\s*)$", re.IGNORECASE)
_REP_RANGE_RE = re.compile(r"^\s*(\d+)\s*-\s*(\d+)\s*$")


def _parse_reps_value(value: object, name: str) -> tuple[int, str, str]:
    if type(value) is int:
        if value < 0:
            raise ValueError(f"{name} must be >= 0.")
        return value, "integer", ""
    if not isinstance(value, str):
        raise TypeError(f"{name} must be an integer or a numeric string.")
    if value.strip().isdigit():
        return int(value.strip()), "string", ""
    match = _REP_RANGE_RE.fullmatch(value)
    if match:
        lower, upper = int(match.group(1)), int(match.group(2))
        if lower < 0 or upper < lower:
            raise ValueError(f"{name} must be a non-negative ascending rep range.")
        return lower, "range", str(upper)
    match = _DURATION_RE.fullmatch(value)
    if match:
        return int(match.group(2)), "duration", match.group(4)
    return 0, "unsupported", ""


def _scaled_count(value: int, factor: float, minimum: int) -> int:
    try:
        return max(
            minimum,
            int((Decimal(value) * Decimal(str(factor))).quantize(Decimal("1"), rounding=ROUND_HALF_UP)),
        )
    except (InvalidOperation, OverflowError) as exc:
        raise ValueError("Scaled exercise value is outside the supported numeric range.") from exc


def _scale_reps_value(value: int | str, factor: float) -> int | str:
    count, value_kind, suffix = _parse_reps_value(value, "reps")
    if value_kind == "unsupported":
        return value
    if value_kind == "range":
        upper = int(suffix)
        lower_scaled = _scale_count_without_increase(count, factor, 1)
        upper_scaled = _scale_count_without_increase(upper, factor, 1)
        return f"{lower_scaled}-{max(lower_scaled, upper_scaled)}"
    minimum = 5 if value_kind == "duration" else 1
    scaled = _scale_count_without_increase(count, factor, minimum)
    if value_kind == "integer":
        return scaled
    if value_kind == "duration":
        return f"{scaled}{suffix}"
    return str(scaled)


def _scale_count_without_increase(value: int, factor: float, minimum: int) -> int:
    if value <= minimum:
        return value
    return min(value, _scaled_count(value, factor, minimum))


def scheduled_rest_dates(
    schedule: list[dict] | None,
    start_date: date,
    end_date: date,
) -> set[date]:
    """Expand a weekly plan's Rest Days to calendar dates in the requested range."""
    if not isinstance(schedule, list) or start_date > end_date:
        return set()
    from src.adaptive_weekly_plan import DAYS

    rest_weekdays = set()
    for entry in schedule:
        if not isinstance(entry, dict):
            continue
        try:
            weekday = DAYS.index(entry.get("day"))
        except ValueError:
            continue
        if entry.get("is_rest") or not entry.get("exercises"):
            rest_weekdays.add(weekday)
    span = (end_date - start_date).days
    return {
        start_date.fromordinal(start_date.toordinal() + offset)
        for offset in range(span + 1)
        if (start_date.weekday() + offset) % 7 in rest_weekdays
    }


def compute_completion_ratio(actual_volume: float, planned_volume: float) -> float:
    """Return actual/planned volume clamped to [0, 1]."""
    actual = _bounded_number(actual_volume, "actual_volume", minimum=0)
    planned = _bounded_number(planned_volume, "planned_volume", minimum=0)
    if planned == 0:
        raise ValueError("planned_volume must be greater than 0.")
    if actual >= planned:
        return 1.0
    try:
        return min(1.0, max(0.0, actual / planned))
    except OverflowError as exc:
        raise ValueError("completion ratio is outside the supported numeric range.") from exc


def apply_deload_to_exercises(exercises: list[Exercise]) -> list[Exercise]:
    """Return a copied exercise list with supported load fields reduced by 15%."""
    _validate_exercises(exercises)
    adjusted = deepcopy(exercises)
    for exercise in adjusted:
        weight = exercise.get("weight_kg")
        if weight is not None:
            try:
                rounded_weight = (
                    (Decimal(str(weight)) * Decimal(str(DELOAD_FACTOR)) * 2)
                    .quantize(Decimal("1"), rounding=ROUND_HALF_UP)
                    / 2
                )
                exercise["weight_kg"] = float(rounded_weight)
            except (InvalidOperation, OverflowError) as exc:
                raise ValueError("Scaled weight_kg is outside the supported numeric range.") from exc
            if not math.isfinite(exercise["weight_kg"]):
                raise ValueError("Scaled weight_kg is outside the supported numeric range.")

        for field in ("reps", "target_reps"):
            if field in exercise and exercise[field] is not None:
                exercise[field] = _scale_reps_value(exercise[field], DELOAD_FACTOR)
        for field in ("duration_sec", "hold_sec", "hold_seconds"):
            if field in exercise and exercise[field] is not None:
                exercise[field] = _scale_count_without_increase(
                    exercise[field], DELOAD_FACTOR, 5
                )
        rest_fields = [
            field
            for field in ("rest_sec", "rest_seconds")
            if field in exercise and exercise[field] is not None
        ]
        if rest_fields:
            for field in rest_fields:
                exercise[field] += 15
        elif "rest_seconds" in exercise and "rest_sec" not in exercise:
            exercise["rest_seconds"] = 75
        else:
            exercise["rest_sec"] = 75
    return adjusted


def _strategy_from_ratio(completion_ratio: float, rpe: float) -> AdaptiveStrategy:
    completion_percent = completion_ratio * 100
    if completion_ratio < DELOAD_COMPLETION_THRESHOLD or rpe >= 9:
        return {
            "strategy": "deload",
            "multiplier": DELOAD_FACTOR,
            "rep_delta": DELOAD_REP_DELTA,
        }
    if (70 <= completion_percent < 85) or (rpe == 8 and completion_percent < 90):
        return {
            "strategy": "minor_deload",
            "multiplier": MINOR_DELOAD_FACTOR,
            "rep_delta": MINOR_DELOAD_REP_DELTA,
        }
    if completion_percent >= 90 and rpe <= 6:
        return {
            "strategy": "overload",
            "multiplier": OVERLOAD_FACTOR,
            "rep_delta": OVERLOAD_REP_DELTA,
        }
    return {"strategy": "maintenance", "multiplier": 1.0, "rep_delta": 0}


def compute_adaptive_adjustment(completion_ratio: float, rpe: int) -> AdaptiveStrategy:
    """Choose one shared adaptive strategy from a ratio in [0, 1] and integer RPE."""
    ratio = _bounded_number(
        completion_ratio, "completion_ratio", minimum=0, maximum=1
    )
    if type(rpe) is not int or not 1 <= rpe <= 10:
        raise ValueError("rpe must be an integer from 1 through 10.")
    return _strategy_from_ratio(ratio, rpe)


def adjust_exercises_for_strategy(
    exercises: list[Exercise],
    strategy: str,
    multiplier: float,
    rep_delta: int = 0,
) -> list[Exercise]:
    """Apply one strategy consistently while preserving plan field types."""
    _validate_exercises(exercises)
    if strategy == "deload":
        return apply_deload_to_exercises(exercises)

    adjusted = deepcopy(exercises)
    for exercise in adjusted:
        if strategy == "minor_deload":
            for field in ("reps", "target_reps"):
                if field in exercise and exercise[field] is not None:
                    exercise[field] = _scale_reps_value(exercise[field], multiplier)
        elif (
            strategy == "overload"
            and "reps" in exercise
            and exercise["reps"] is not None
        ):
            count, value_kind, suffix = _parse_reps_value(exercise["reps"], "reps")
            if value_kind in ("duration", "unsupported"):
                continue
            if value_kind == "range":
                upper = int(suffix)
                exercise["reps"] = f"{min(50, count + rep_delta)}-{min(50, upper + rep_delta)}"
            else:
                scaled = min(50, count + rep_delta)
                exercise["reps"] = scaled if value_kind == "integer" else str(scaled)
    return adjusted


def find_next_matching_session(
    schedule: list[dict],
    source_exercises: list[dict],
    source_date: date,
) -> tuple[int, list[int]] | None:
    """Find the next uncompleted planned day sharing an exercise or muscle group."""
    if not isinstance(schedule, list) or not isinstance(source_exercises, list):
        return None

    from src.adaptive_weekly_plan import DAYS, muscle_tags

    def primary_muscle_tags(exercise: dict) -> set[str]:
        primary_muscle = exercise.get("primary_muscle")
        if not primary_muscle:
            primary_muscle = " ".join(exercise.get("primary_muscles", []))
        if not primary_muscle:
            return set()
        return muscle_tags({"exercises": [{"primary_muscle": primary_muscle}]})

    target_ids = {
        str(ex.get("id") or ex.get("exercise_id"))
        for ex in source_exercises
        if isinstance(ex, dict) and (ex.get("id") or ex.get("exercise_id"))
    }
    target_muscles = set()
    for exercise in source_exercises:
        if not isinstance(exercise, dict):
            continue
        target_muscles.update(primary_muscle_tags(exercise))
    if not target_ids and not target_muscles:
        return None

    entries = []
    for index, day in enumerate(schedule):
        if not isinstance(day, dict):
            continue
        try:
            weekday = DAYS.index(day.get("day"))
        except ValueError:
            continue
        days_until = (weekday - source_date.weekday()) % 7 or 7
        entries.append((days_until, index, day))

    ordered_entries = sorted(entries)
    for match_by in ("id", "primary_muscle"):
        for _, day_index, day in ordered_entries:
            if (
                day.get("is_rest")
                or day.get("workout_status") == "completed"
                or day.get("is_completed")
            ):
                continue
            exercise_indexes = []
            for exercise_index, exercise in enumerate(day.get("exercises", [])):
                if not isinstance(exercise, dict) or exercise.get("paused"):
                    continue
                exercise_id = str(exercise.get("id") or exercise.get("exercise_id") or "")
                matches = (
                    exercise_id in target_ids
                    if match_by == "id"
                    else bool(primary_muscle_tags(exercise) & target_muscles)
                )
                if matches:
                    exercise_indexes.append(exercise_index)
            if exercise_indexes:
                return day_index, exercise_indexes
    return None


def evaluate_adaptive_deload(
    completion_ratio: float,
    rpe: float,
    exercises: list[Exercise],
) -> DeloadProposal:
    """Recommend a 15% deload below 70% completion or at RPE 9 and above."""
    ratio = _bounded_number(completion_ratio, "completion_ratio", minimum=0, maximum=1)
    perceived_effort = _bounded_number(rpe, "rpe", minimum=1, maximum=10)
    _validate_exercises(exercises)

    reasons = []
    strategy = _strategy_from_ratio(ratio, perceived_effort)["strategy"]
    if strategy == "deload" and ratio < DELOAD_COMPLETION_THRESHOLD:
        reasons.append("completion_below_70_percent")
    if strategy == "deload" and perceived_effort >= 9:
        reasons.append("rpe_at_least_9")

    should_deload = bool(reasons)
    return {
        "should_deload": should_deload,
        "factor": DELOAD_FACTOR if should_deload else 1.0,
        "reasons": reasons,
        "adjusted_exercises": (
            apply_deload_to_exercises(exercises) if should_deload else deepcopy(exercises)
        ),
    }


def evaluate_minimum_streak(
    completion_ratio: float | None,
    active_minutes: float,
    current_streak: int,
    last_qualified_date: date | None,
    current_date: date,
    *,
    completed_reps: int,
    status: str,
    scheduled_rest_days: set[date] | None = None,
) -> StreakResult:
    """Evaluate the minimum streak rule with same-day idempotency and date-gap handling."""
    ratio = (
        None
        if completion_ratio is None
        else _bounded_number(completion_ratio, "completion_ratio", minimum=0, maximum=1)
    )
    active = _bounded_number(active_minutes, "active_minutes", minimum=0)
    if type(completed_reps) is not int:
        raise TypeError("completed_reps must be an integer.")
    if completed_reps < 0:
        raise ValueError("completed_reps must be >= 0.")
    if status not in ("completed", "abandoned"):
        raise ValueError("status must be 'completed' or 'abandoned'.")
    if type(current_streak) is not int:
        raise TypeError("current_streak must be an integer.")
    if current_streak < 0:
        raise ValueError("current_streak must be >= 0.")
    if isinstance(current_date, datetime) or not isinstance(current_date, date):
        raise TypeError("current_date must be a date.")
    if last_qualified_date is not None:
        if isinstance(last_qualified_date, datetime) or not isinstance(last_qualified_date, date):
            raise TypeError("last_qualified_date must be a date or None.")
        if last_qualified_date > current_date:
            raise ValueError("last_qualified_date cannot be after current_date.")

    rest_days = scheduled_rest_days or set()
    for rest_day in rest_days:
        if isinstance(rest_day, datetime) or not isinstance(rest_day, date):
            raise TypeError("scheduled_rest_days must contain date values.")

    qualified = (
        status == "completed"
        and completed_reps > 0
        and (
            (ratio is not None and ratio >= MINIMUM_STREAK_COMPLETION_THRESHOLD)
            or active >= MINIMUM_ACTIVE_MINUTES
        )
    )
    if qualified:
        if last_qualified_date is None:
            new_streak, status = 1, "qualified"
        else:
            gap = (current_date - last_qualified_date).days
            missed_days = {
                last_qualified_date.fromordinal(last_qualified_date.toordinal() + offset)
                for offset in range(1, gap)
            }
            if gap == 0:
                new_streak, status = max(1, current_streak), "already_qualified_today"
            elif missed_days.issubset(rest_days):
                new_streak, status = current_streak + 1, "streak_extended"
            else:
                new_streak, status = 1, "streak_restarted"
        return {
            "qualified": True,
            "new_streak": new_streak,
            "last_qualified_date": current_date,
            "status": status,
        }

    missed_days = (
        {
            last_qualified_date.fromordinal(last_qualified_date.toordinal() + offset)
            for offset in range(1, (current_date - last_qualified_date).days)
        }
        if last_qualified_date is not None
        else set()
    )
    expired = last_qualified_date is not None and not missed_days.issubset(rest_days)
    return {
        "qualified": False,
        "new_streak": 0 if expired else current_streak,
        "last_qualified_date": last_qualified_date,
        "status": "streak_expired" if expired else "not_qualified",
    }


def evaluate_post_workout(
    actual_volume: float,
    planned_volume: float,
    rpe: float,
    active_minutes: float,
    current_streak: int,
    last_qualified_date: date | None,
    current_date: date,
    exercises: list[Exercise],
    *,
    completed_reps: int,
    status: str,
    scheduled_rest_days: set[date] | None = None,
    streak_completion_ratio: float | None = None,
) -> PostWorkoutEvaluation:
    """Combine completion, next-session deload, and streak evaluation."""
    ratio = compute_completion_ratio(actual_volume, planned_volume)
    streak_ratio = (
        ratio
        if streak_completion_ratio is None
        else _bounded_number(
            streak_completion_ratio,
            "streak_completion_ratio",
            minimum=0,
            maximum=1,
        )
    )
    return {
        "completion_ratio": ratio,
        "strategy": _strategy_from_ratio(
            ratio, _bounded_number(rpe, "rpe", minimum=1, maximum=10)
        ),
        "deload_proposal": evaluate_adaptive_deload(ratio, rpe, exercises),
        "streak_result": evaluate_minimum_streak(
            streak_ratio,
            active_minutes,
            current_streak,
            last_qualified_date,
            current_date,
            completed_reps=completed_reps,
            status=status,
            scheduled_rest_days=scheduled_rest_days,
        ),
    }
