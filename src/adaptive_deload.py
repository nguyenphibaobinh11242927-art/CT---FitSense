"""Pure helpers for adaptive deload recommendations and minimum workout streaks."""

from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import math
from typing import TypedDict


DELOAD_FACTOR = 0.85
DELOAD_COMPLETION_THRESHOLD = 0.70
MINIMUM_STREAK_COMPLETION_THRESHOLD = 0.50
MINIMUM_ACTIVE_MINUTES = 10.0


class Exercise(TypedDict, total=False):
    """Exercise fields whose loads can be adapted for the next workout."""

    weight_kg: float
    reps: int
    target_reps: int
    duration_sec: int
    hold_sec: int
    hold_seconds: int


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
            if field in exercise:
                _bounded_number(exercise[field], f"exercises[{index}].{field}", minimum=0)
        for field in ("reps", "target_reps", "duration_sec", "hold_sec", "hold_seconds"):
            if field not in exercise:
                continue
            value = exercise[field]
            if type(value) is not int:
                raise TypeError(f"exercises[{index}].{field} must be an integer.")
            if value < 0:
                raise ValueError(f"exercises[{index}].{field} must be >= 0.")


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
            if field in exercise:
                exercise[field] = max(1, math.floor(exercise[field] * DELOAD_FACTOR + 0.5))
        for field in ("duration_sec", "hold_sec", "hold_seconds"):
            if field in exercise:
                exercise[field] = max(5, math.floor(exercise[field] * DELOAD_FACTOR + 0.5))
    return adjusted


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
    if ratio < DELOAD_COMPLETION_THRESHOLD:
        reasons.append("completion_below_70_percent")
    if perceived_effort >= 9:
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
    completion_ratio: float,
    active_minutes: float,
    current_streak: int,
    last_qualified_date: date | None,
    current_date: date,
) -> StreakResult:
    """Evaluate the minimum streak rule with same-day idempotency and date-gap handling."""
    ratio = _bounded_number(completion_ratio, "completion_ratio", minimum=0, maximum=1)
    active = _bounded_number(active_minutes, "active_minutes", minimum=0)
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

    qualified = (
        ratio >= MINIMUM_STREAK_COMPLETION_THRESHOLD
        or active >= MINIMUM_ACTIVE_MINUTES
    )
    if qualified:
        if last_qualified_date is None:
            new_streak, status = 1, "qualified"
        else:
            gap = (current_date - last_qualified_date).days
            if gap == 0:
                new_streak, status = max(1, current_streak), "already_qualified_today"
            elif gap == 1:
                new_streak, status = current_streak + 1, "streak_extended"
            else:
                new_streak, status = 1, "streak_restarted"
        return {
            "qualified": True,
            "new_streak": new_streak,
            "last_qualified_date": current_date,
            "status": status,
        }

    expired = (
        last_qualified_date is not None
        and (current_date - last_qualified_date).days > 1
    )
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
) -> PostWorkoutEvaluation:
    """Combine completion, next-session deload, and streak evaluation."""
    ratio = compute_completion_ratio(actual_volume, planned_volume)
    return {
        "completion_ratio": ratio,
        "deload_proposal": evaluate_adaptive_deload(ratio, rpe, exercises),
        "streak_result": evaluate_minimum_streak(
            ratio, active_minutes, current_streak, last_qualified_date, current_date
        ),
    }
