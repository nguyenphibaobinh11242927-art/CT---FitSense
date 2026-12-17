"""Smart Weekly Planner API Router."""

from datetime import date, datetime, timedelta
import logging
import re
from typing import Any
from copy import deepcopy
from fastapi import APIRouter, HTTPException, Request

logger = logging.getLogger("fitsense.planner")


def _today() -> date:
    return action_storage.date.today()

from backend.schemas import (
    DayUpdateRequest,
    ExerciseSwapRequest,
    PlanGenerationRequest,
    PlanUploadRequest,
    StartDayWorkoutRequest,
)
from backend.routers.auth import DEMO_EMAIL, resolve_request_user_email
from backend import weekly_action_storage as action_storage
from backend.routers.exercises import get_catalog
from src.profile import load_profile
from src.planner_generation import (
    DEFAULT_DAYS,
    adjust_schedule_workout_days,
    extract_days_per_week,
    extract_supported_profile_filters,
    generate_ai_schedule,
    planner_profile_filters,
    profile_goal_id,
)
from src.local_ai import LocalAIServiceError, complete_with_ollama
from src.adaptive_weekly_plan import (
    DAYS,
    generate_next_week_schedule,
    recovery_warnings,
    restructure_schedule_for_new_week,
    start_actual_workout,
)
from src.exercise_library import EQUIPMENT, INJURIES, MUSCLES, TIMED_EXERCISE_IDS, compatible_replacements, normalize, resolve_exercise
from src.planner_view import parse_uploaded_plan
from src.workout_planner import WEEKLY_PLAN_SCHEMA, WorkoutPlanError

router = APIRouter(prefix="/api/planner", tags=["Planner"])

DEFAULT_WEEKLY_SCHEDULE = [
    {
        "day": "Thứ 2",
        "focus": "Thân trên: Ngực & Tay sau (Push Focus)",
        "is_rest": False,
        "is_completed": False,
        "ai_reason": "Tập trung nhóm cơ đẩy; kích thích sợi cơ nhanh và xây dựng sức mạnh cơ bản.",
        "exercises": [
            {
                "id": "push_up",
                "name": "Standard Push-up (Hít đất chuẩn)",
                "sets": 3,
                "reps": "12",
                "rest_sec": 60,
                "primary_muscle": "Ngực (Chest)",
                "secondary_muscle": "Tay sau, Vai",
                "equipment": "Bodyweight",
                "difficulty": "Intermediate",
                "substitute": "Knee Push-up",
            },
            {
                "id": "bench_dip",
                "name": "Dips trên ghế (Bench Dips)",
                "sets": 3,
                "reps": "15",
                "rest_sec": 45,
                "primary_muscle": "Tay sau (Triceps)",
                "secondary_muscle": "Ngực dưới",
                "equipment": "Ghế / Giường",
                "difficulty": "Beginner",
                "substitute": "Diamond Push-up",
            },
            {
                "id": "plank",
                "name": "Plank Tĩnh (Core Stability)",
                "sets": 3,
                "reps": "45s",
                "rest_sec": 45,
                "primary_muscle": "Bụng & Core",
                "secondary_muscle": "Lưng dưới",
                "equipment": "Thảm",
                "difficulty": "Beginner",
                "substitute": "Dead Bug",
            },
        ],
    },
    {
        "day": "Thứ 3",
        "focus": "Thân dưới & Mông (Lower Body)",
        "is_rest": False,
        "is_completed": False,
        "ai_reason": "Kiểm soát góc gối tối ưu để phát triển cơ đùi trước và cơ mông săn chắc.",
        "exercises": [
            {
                "id": "squat",
                "name": "Squat Thể dục (Bodyweight Squat)",
                "sets": 4,
                "reps": "15",
                "rest_sec": 60,
                "primary_muscle": "Đùi trước (Quads)",
                "secondary_muscle": "Mông",
                "equipment": "Bodyweight",
                "difficulty": "Beginner",
                "substitute": "Wall Sit (Ngồi tựa tường)",
            },
            {
                "id": "glute_bridge",
                "name": "Glute Bridge (Nâng mông trên thảm)",
                "sets": 3,
                "reps": "20",
                "rest_sec": 45,
                "primary_muscle": "Mông (Glutes)",
                "secondary_muscle": "Đùi sau",
                "equipment": "Thảm",
                "difficulty": "Beginner",
                "substitute": "Single Leg Bridge",
            },
            {
                "id": "calf_raise",
                "name": "Calf Raises (Nhón bắp chân)",
                "sets": 3,
                "reps": "25",
                "rest_sec": 30,
                "primary_muscle": "Bắp chân",
                "secondary_muscle": "Cổ chân",
                "equipment": "Bodyweight",
                "difficulty": "Beginner",
                "substitute": "Seated Calf Raise",
            },
        ],
    },
    {
        "day": "Thứ 4",
        "focus": "Nghỉ ngơi phục hồi cơ bắp (Rest Day)",
        "is_rest": True,
        "is_completed": False,
        "ai_reason": "Chu kỳ 48h để cơ bắp tổng hợp protein và tái tạo glycogen năng lượng.",
        "exercises": [],
    },
    {
        "day": "Thứ 5",
        "focus": "Thân trên: Lưng xô & Tay trước (Pull Focus)",
        "is_rest": False,
        "is_completed": False,
        "ai_reason": "Cân bằng cơ đối kháng thân trên, cải thiện tư thế đứng thẳng chống gù lưng.",
        "exercises": [
            {
                "id": "standing_w_raise",
                "name": "Đưa tay chữ W đứng (Standing W Raise)",
                "sets": 3,
                "reps": "12",
                "rest_sec": 60,
                "primary_muscle": "Lưng / xô, Vai",
                "secondary_muscle": "Tay sau",
                "equipment": "Bodyweight",
                "difficulty": "Beginner",
                "substitute": "Superman giữ tĩnh",
            },
            {
                "id": "superman",
                "name": "Superman giữ tĩnh (Superman Hold)",
                "sets": 3,
                "reps": "15",
                "rest_sec": 45,
                "primary_muscle": "Lưng / xô",
                "secondary_muscle": "Mông, Đùi sau",
                "equipment": "Thảm",
                "difficulty": "Beginner",
                "substitute": "Bird Dog",
            },
        ],
    },
    {
        "day": "Thứ 6",
        "focus": "Toàn thân & Sức bền tim mạch (Fullbody Endurance)",
        "is_rest": False,
        "is_completed": False,
        "ai_reason": "Đốt mỡ chuyển hóa và tăng cường dung tích thông khí của phổi.",
        "exercises": [
            {
                "id": "jumping_jack",
                "name": "Jumping Jacks (Nhảy dang tay chân nhẹ)",
                "sets": 3,
                "reps": "40s",
                "rest_sec": 45,
                "primary_muscle": "Toàn thân & Tim mạch",
                "secondary_muscle": "Bắp chân",
                "equipment": "Bodyweight",
                "difficulty": "Beginner",
                "substitute": "Step Jacks",
            },
            {
                "id": "plank_shoulder_tap",
                "name": "Plank chạm vai (Plank Shoulder Tap)",
                "sets": 3,
                "reps": "20",
                "rest_sec": 45,
                "primary_muscle": "Bụng / core",
                "secondary_muscle": "Vai, Tay sau",
                "equipment": "Thảm",
                "difficulty": "Intermediate",
                "substitute": "Dead Bug",
            },
        ],
    },
    {
        "day": "Thứ 7",
        "focus": "Nghỉ ngơi phục hồi (Rest Day)",
        "is_rest": True,
        "is_completed": False,
        "ai_reason": "Thư giãn hệ thống thần kinh và dây chằng.",
        "exercises": [],
    },
    {
        "day": "Chủ Nhật",
        "focus": "Giãn cơ & Khớp dẻo dai (Active Recovery)",
        "is_rest": True,
        "is_completed": False,
        "ai_reason": "Giải phóng căng cứng cơ bắp chuẩn bị năng lượng cho tuần mới.",
        "exercises": [],
    },
]

# Per-user active weekly schedule storage
USER_SCHEDULES: dict[str, list[dict[str, Any]]] = {}
USER_WEEK_NUMBERS: dict[str, int] = {}
_LOADED_PLAN_WEEKS: dict[str, str] = {}


_DAY_ALIASES = {
    "thứ 2": "Thứ 2",
    "thứ hai": "Thứ 2",
    "thu 2": "Thứ 2",
    "monday": "Thứ 2",
    "mon": "Thứ 2",
    "thứ 3": "Thứ 3",
    "thứ ba": "Thứ 3",
    "thu 3": "Thứ 3",
    "tuesday": "Thứ 3",
    "tue": "Thứ 3",
    "thứ 4": "Thứ 4",
    "thứ tư": "Thứ 4",
    "thu 4": "Thứ 4",
    "wednesday": "Thứ 4",
    "wed": "Thứ 4",
    "thứ 5": "Thứ 5",
    "thứ năm": "Thứ 5",
    "thu 5": "Thứ 5",
    "thursday": "Thứ 5",
    "thu": "Thứ 5",
    "thứ 6": "Thứ 6",
    "thứ sáu": "Thứ 6",
    "thu 6": "Thứ 6",
    "friday": "Thứ 6",
    "fri": "Thứ 6",
    "thứ 7": "Thứ 7",
    "thứ bảy": "Thứ 7",
    "thu 7": "Thứ 7",
    "saturday": "Thứ 7",
    "sat": "Thứ 7",
    "chủ nhật": "Chủ Nhật",
    "chu nhat": "Chủ Nhật",
    "cn": "Chủ Nhật",
    "sunday": "Chủ Nhật",
    "sun": "Chủ Nhật",
}


def _safe_load_profile(email: str) -> dict[str, Any] | None:
    try:
        return load_profile(email)
    except ValueError:
        logger.warning("Corrupt profile JSON encountered in planner for %s; falling back.", email)
        return None


def _normalize_canonical_schedule(raw_days: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_day: dict[str, dict[str, Any]] = {}
    for entry in raw_days or []:
        if not isinstance(entry, dict):
            continue
        raw_name = str(entry.get("day") or "").strip()
        canonical = _DAY_ALIASES.get(raw_name.lower())
        if canonical is None:
            canonical = next((d for d in DEFAULT_DAYS if d.lower() == raw_name.lower()), None)
        if canonical is None:
            continue
        exercises = entry.get("exercises")
        normalized_ex = [dict(e) for e in exercises if isinstance(e, dict)] if isinstance(exercises, list) else []
        is_rest = bool(entry.get("is_rest")) or len(normalized_ex) == 0
        by_day[canonical] = {
            **entry,
            "day": canonical,
            "focus": entry.get("focus") or ("Nghỉ ngơi phục hồi (Rest Day)" if is_rest else "Kế hoạch Tự chọn"),
            "is_rest": is_rest,
            "is_completed": bool(entry.get("is_completed", False)),
            "ai_reason": entry.get("ai_reason") or "Nhập từ file kế hoạch cá nhân.",
            "exercises": [] if is_rest else normalized_ex,
        }
    canonical_plan: list[dict[str, Any]] = []
    for day_name in DEFAULT_DAYS:
        if day_name in by_day:
            canonical_plan.append(by_day[day_name])
        else:
            canonical_plan.append({
                "day": day_name,
                "focus": "Nghỉ ngơi phục hồi (Rest Day)",
                "is_rest": True,
                "is_completed": False,
                "ai_reason": "Ngày nghỉ phục hồi tự động bổ sung.",
                "exercises": [],
            })
    return canonical_plan


@action_storage.synchronized_plan
def get_user_schedule(email: str, *, today: date | None = None) -> list[dict[str, Any]]:
    ref_today = today or _today()
    current_monday = ref_today - timedelta(days=ref_today.weekday())
    week = action_storage.plan_path(email, ref_today).stem
    previous = _LOADED_PLAN_WEEKS.get(email)
    if email not in USER_SCHEDULES or (previous is not None and previous != week):
        if email == "guest":
            if email not in USER_SCHEDULES:
                USER_SCHEDULES[email] = deepcopy(DEFAULT_WEEKLY_SCHEDULE)
        else:
            try:
                exact_plan = action_storage.read_plan(email, ref_today)
            except (OSError, ValueError) as exc:
                raise HTTPException(500, "Không thể đọc lịch tuần đã lưu.") from exc

            if exact_plan is not None:
                if any(
                    not d.get("is_rest")
                    and not d.get("is_completed")
                    and d.get("workout_status") not in {"completed", "in_progress"}
                    and len([e.get("id") for e in d.get("exercises", []) if e.get("id")])
                    != len({e.get("id") for e in d.get("exercises", []) if e.get("id")})
                    for d in exact_plan
                ):
                    if _repair_auto_duplicate_exercises(
                        exact_plan, _safe_load_profile(email) or {}, get_catalog()
                    ):
                        _sync_action_plan(email, exact_plan, today=ref_today)
                USER_SCHEDULES[email] = exact_plan
                stored_week = action_storage.read_latest_week_number(email, ref_today)
                if stored_week is not None:
                    USER_WEEK_NUMBERS[email] = stored_week
            else:
                prev_plan, prev_monday = action_storage.read_latest_plan_with_monday(email, ref_today)
                workouts: list[dict[str, Any]] | None = None
                evaluations: list[dict[str, Any]] | None = None
                if prev_plan is None:
                    if email != DEMO_EMAIL:
                        from backend.routers import progress
                        workouts, evaluations = progress.read_progress_snapshot(email)
                        if any(
                            isinstance(w, dict) and str(w.get("actual_date") or "") < current_monday.isoformat()
                            and len(str(w.get("actual_date") or "")) == 10
                            for w in workouts
                        ):
                            prev_plan = deepcopy(DEFAULT_WEEKLY_SCHEDULE)
                            prev_monday = current_monday - timedelta(days=7)

                if prev_plan is not None and prev_monday is not None and prev_monday < current_monday:
                    prev_week = action_storage.read_latest_week_number(email, ref_today) or USER_WEEK_NUMBERS.get(email, 1)
                    next_week_num = prev_week + 1
                    if workouts is None or evaluations is None:
                        from backend.routers import progress
                        workouts, evaluations = progress.read_progress_snapshot(email)
                    profile = _safe_load_profile(email) or {}
                    catalog = get_catalog()
                    new_schedule, summary = restructure_schedule_for_new_week(
                        prev_plan,
                        week_number=next_week_num,
                        workouts=workouts,
                        evaluations=evaluations,
                        profile=profile,
                        catalog=catalog,
                        reference_date=ref_today,
                    )
                    try:
                        action_storage.save_plan(email, new_schedule, ref_today)
                        action_storage.save_week_number(
                            email, next_week_num, ref_today, restructure_summary=summary
                        )
                    except (OSError, ValueError) as exc:
                        raise HTTPException(500, "Không thể lưu lịch tuần mới tự động.") from exc
                    USER_SCHEDULES[email] = new_schedule
                    USER_WEEK_NUMBERS[email] = next_week_num
                    from backend.routers.progress import clear_auto_applied_baselines
                    clear_auto_applied_baselines(email)
                else:
                    if email not in USER_SCHEDULES:
                        initial_plan = deepcopy(DEFAULT_WEEKLY_SCHEDULE)
                        user_prof = _safe_load_profile(email)
                        target_days = extract_days_per_week(user_prof)
                        if target_days is not None and target_days != 4:
                            initial_plan, _ = adjust_schedule_workout_days(
                                initial_plan,
                                target_days,
                                profile=user_prof,
                                catalog=get_catalog(),
                                min_editable_index=0,
                            )
                        USER_SCHEDULES[email] = initial_plan
                    stored_week = action_storage.read_latest_week_number(email, ref_today)
                    if stored_week is not None and email not in USER_WEEK_NUMBERS:
                        USER_WEEK_NUMBERS[email] = stored_week
    _LOADED_PLAN_WEEKS[email] = week
    return USER_SCHEDULES[email]


def _sync_action_plan(email, schedule, *, today: date | None = None):
    if not email or email == "guest":
        return
    ref_today = today or _today()
    try:
        action_storage.validate_schedule(schedule)
    except ValueError as exc:
        logger.error("Invalid weekly schedule passed to _sync_action_plan for %s: %s", email, exc)
        raise HTTPException(500, "Không thể lưu lịch tuần do định dạng không hợp lệ.") from exc
    try:
        if action_storage.plan_path(email, ref_today).exists():
            action_storage.read_plan(email, ref_today)
        action_storage.save_plan(email, schedule, ref_today)
    except (OSError, ValueError) as exc:
        raise HTTPException(500, "Không thể lưu lịch tuần.") from exc


def _catalog_exercise(exercise: dict, catalog: list[dict]) -> dict | None:
    identified = next((entry for entry in catalog if entry["id"] == exercise.get("id")), None)
    return identified or resolve_exercise(exercise.get("name", ""), catalog)


def _add_catalog_ids(day: dict, catalog: list[dict]) -> None:
    for exercise in day["exercises"]:
        entry = _catalog_exercise(exercise, catalog)
        exercise["id"] = entry["id"] if entry else None


_DAY_INDEX_BY_NORM: dict[str, int] = {
    normalize(name): idx for idx, name in enumerate(DEFAULT_DAYS)
}


def _safe_non_neg_int(value: Any) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, int):
        return max(0, value)
    if isinstance(value, float):
        return max(0, int(round(value))) if value == value else 0
    if isinstance(value, str):
        cleaned = value.strip()
        if cleaned.isdigit():
            return int(cleaned)
    return 0


def _parse_workout_record_date(record: dict[str, Any]) -> date | None:
    for field in ("actual_date", "completed_at", "date"):
        raw = record.get(field)
        if not isinstance(raw, str):
            continue
        text = raw.strip()
        if not text:
            continue
        if field == "completed_at" and len(text) >= 10:
            text = text[:10]
        try:
            return date.fromisoformat(text)
        except ValueError:
            pass
        for fmt in ("%d/%m/%Y", "%Y/%m/%d"):
            try:
                return datetime.strptime(text, fmt).date()
            except ValueError:
                continue
    return None


def _extract_completed_items_from_record(
    record: dict[str, Any],
    catalog: list[dict],
) -> list[dict[str, Any]]:
    """Extract exercises with positive completed reps or hold seconds from one workout record."""
    items: list[dict[str, Any]] = []
    sub_exercises = record.get("exercises")
    if isinstance(sub_exercises, list) and sub_exercises:
        for ex in sub_exercises:
            if not isinstance(ex, dict):
                continue
            ex_id = str(ex.get("id") or ex.get("exercise_id") or "").strip()
            ex_name = str(ex.get("name") or ex.get("exercise_name") or ex_id).strip()
            reps = _safe_non_neg_int(ex.get("reps"))
            dur = _safe_non_neg_int(ex.get("duration_sec") or ex.get("duration_seconds"))
            if reps <= 0 and dur <= 0:
                continue
            resolved = _catalog_exercise({"id": ex_id, "name": ex_name}, catalog)
            canon_id = str(resolved["id"]) if resolved and resolved.get("id") else normalize(ex_id).replace(" ", "_").replace("-", "_")
            is_timed = bool(ex.get("is_timed")) or (canon_id in TIMED_EXERCISE_IDS and reps <= 0) or (reps <= 0 and dur > 0)
            items.append({
                "id": canon_id,
                "name": str(resolved["name"]) if resolved and resolved.get("name") else ex_name,
                "reps": reps,
                "duration_sec": dur,
                "is_timed": is_timed,
            })
        if items:
            return items

    raw_sets = record.get("sets")
    if isinstance(raw_sets, list) and raw_sets:
        reps_by_id: dict[str, int] = {}
        for entry in raw_sets:
            if not isinstance(entry, dict):
                continue
            ex_id = str(entry.get("exercise_id") or "").strip()
            set_reps = _safe_non_neg_int(entry.get("reps"))
            if not ex_id or set_reps <= 0:
                continue
            reps_by_id[ex_id] = reps_by_id.get(ex_id, 0) + set_reps
        for ex_id, total_reps in reps_by_id.items():
            resolved = _catalog_exercise({"id": ex_id, "name": ""}, catalog)
            canon_id = str(resolved["id"]) if resolved and resolved.get("id") else normalize(ex_id).replace(" ", "_").replace("-", "_")
            items.append({
                "id": canon_id,
                "name": str(resolved["name"]) if resolved and resolved.get("name") else ex_id,
                "reps": total_reps,
                "duration_sec": 0,
                "is_timed": False,
            })
        if items:
            return items

    ex_id = str(record.get("exercise_id") or "").strip()
    ex_name = str(record.get("exercise_name") or record.get("session_name") or ex_id).strip()
    reps = _safe_non_neg_int(record.get("reps"))
    dur = _safe_non_neg_int(record.get("active_seconds") or record.get("duration_sec") or record.get("duration_seconds"))
    if (ex_id or ex_name) and (reps > 0 or dur > 0):
        resolved = _catalog_exercise({"id": ex_id, "name": ex_name}, catalog)
        canon_id = str(resolved["id"]) if resolved and resolved.get("id") else normalize(ex_id).replace(" ", "_").replace("-", "_")
        is_timed = bool(record.get("is_timed")) or (canon_id in TIMED_EXERCISE_IDS and reps <= 0) or (reps <= 0 and dur > 0)
        items.append({
            "id": canon_id,
            "name": str(resolved["name"]) if resolved and resolved.get("name") else ex_name,
            "reps": reps,
            "duration_sec": dur,
            "is_timed": is_timed,
        })
    return items


def _annotate_schedule_completion(
    schedule: list[dict[str, Any]],
    history: list[dict[str, Any]],
    today_date: date,
    catalog: list[dict],
) -> None:
    """Annotate current-week exercises and days with completion metadata from workout history."""
    week_start = today_date - timedelta(days=today_date.weekday())
    week_end = week_start + timedelta(days=6)

    per_day_entries: dict[int, dict[str, dict[str, Any]]] = {idx: {} for idx in range(7)}
    per_day_id_key: dict[int, dict[str, str]] = {idx: {} for idx in range(7)}
    per_day_name_key: dict[int, dict[str, str]] = {idx: {} for idx in range(7)}

    for record in history or []:
        if not isinstance(record, dict):
            continue
        status = str(record.get("status") or "completed").strip().lower()
        if status != "completed":
            continue
        rec_date = _parse_workout_record_date(record)
        if rec_date is None or not (week_start <= rec_date <= week_end):
            continue

        raw_day = record.get("day")
        norm_day = normalize(raw_day) if isinstance(raw_day, str) else ""
        day_idx = _DAY_INDEX_BY_NORM.get(norm_day, rec_date.weekday())

        for item in _extract_completed_items_from_record(record, catalog):
            canon_id = item["id"]
            norm_name = normalize(item["name"])
            key = f"id:{canon_id}" if canon_id else f"name:{norm_name}"
            if not key or key in {"id:", "name:"}:
                continue
            bucket = per_day_entries[day_idx].setdefault(
                key,
                {"reps": 0, "duration_sec": 0, "is_timed": False},
            )
            bucket["reps"] += item["reps"]
            bucket["duration_sec"] += item["duration_sec"]
            bucket["is_timed"] = bool(bucket["is_timed"] or item["is_timed"])
            if canon_id:
                per_day_id_key[day_idx][canon_id] = key
            if norm_name:
                per_day_name_key[day_idx][norm_name] = key

    for idx, day in enumerate(schedule):
        day_norm = normalize(str(day.get("day") or ""))
        day_idx = _DAY_INDEX_BY_NORM.get(day_norm, idx if idx < 7 else 0)
        exercises = day.get("exercises") or []
        if day.get("is_rest") or not exercises:
            day["completed_exercise_count"] = 0
            day["total_exercise_count"] = 0
            continue

        id_map = per_day_id_key.get(day_idx, {})
        name_map = per_day_name_key.get(day_idx, {})
        entries = per_day_entries.get(day_idx, {})

        completed_trainable = 0
        total_trainable = 0
        for ex in exercises:
            ex_id = str(ex.get("id") or "").strip()
            ex_name_norm = normalize(str(ex.get("name") or ""))
            match_key = (id_map.get(ex_id) if ex_id else None) or (name_map.get(ex_name_norm) if ex_name_norm else None)
            matched = entries.get(match_key) if match_key else None
            if matched:
                ex["is_completed"] = True
                ex["completed_reps"] = matched["reps"]
                ex["completed_duration_sec"] = matched["duration_sec"]
                ex["completed_is_timed"] = bool(matched["is_timed"])
            else:
                ex.pop("is_completed", None)
                ex.pop("completed_reps", None)
                ex.pop("completed_duration_sec", None)
                ex.pop("completed_is_timed", None)
            if not ex.get("paused"):
                total_trainable += 1
                if matched:
                    completed_trainable += 1

        day["completed_exercise_count"] = completed_trainable
        day["total_exercise_count"] = total_trainable
        if total_trainable > 0 and completed_trainable >= total_trainable:
            day["is_completed"] = True
            day["workout_status"] = "completed"


@router.get("/week")
def get_week(request: Request):
    email = resolve_request_user_email(request) or "guest"
    today_date = _today()
    schedule = deepcopy(get_user_schedule(email, today=today_date))

    today_weekday_idx = today_date.weekday()
    today_name = DEFAULT_DAYS[today_weekday_idx]

    # Calculate warnings
    warnings_by_day = {}
    catalog = get_catalog()
    for day in schedule:
        _add_catalog_ids(day, catalog)
    from backend.routers import progress

    with progress._PROGRESS_LOCK:
        progress.ensure_user_progress_loaded(email)
        if email == "guest" and progress._is_using_real_lists() and progress._CURRENT_PROGRESS_EMAIL is not None:
            history_snap = []
        else:
            history_snap = list(progress.WORKOUT_HISTORY)
    _annotate_schedule_completion(schedule, history_snap, today_date, catalog)
    for day_data in schedule:
        day_name = day_data["day"]
        day_warns = recovery_warnings(day_data, today_date, history_snap, schedule)
        if day_warns:
            warnings_by_day[day_name] = day_warns

    week_meta = action_storage.read_week_meta(email, today_date) if email != "guest" else None
    return {
        "schedule": schedule,
        "week_number": USER_WEEK_NUMBERS.get(email, 1),
        "today_name": today_name,
        "today_weekday_index": today_weekday_idx,
        "warnings": warnings_by_day,
        "week_restructure_summary": week_meta.get("restructure_summary") if isinstance(week_meta, dict) else None,
    }


@router.post("/generate")
def generate_schedule(payload: PlanGenerationRequest, request: Request):
    email = resolve_request_user_email(request) or "guest"
    profile = (_safe_load_profile(email) if email != "guest" else None) or {
        "goal": "Sức bền",
        "fitness_level": "Beginner (Người mới bắt đầu)",
        "restrictions": ["Không có hạn chế nào (Thể trạng hoàn toàn khỏe mạnh)"],
        "equipment": ["Không có dụng cụ (Chỉ tập Bodyweight)"],
    }
    
    if not payload.use_ai:
        raise HTTPException(status_code=400, detail="Chọn Tạo giáo án AI hoặc dùng nút đặt lại lịch mẫu.")
    goal_label = payload.goal or profile.get("goal", "Sức bền")
    goal_key = profile_goal_id(goal_label)
    if goal_key is None:
        raise HTTPException(status_code=422, detail="Hãy chọn mục tiêu Sức bền, Dẻo dai hoặc Đốt mỡ.")
    catalog = get_catalog()
    
    try:
        new_plan = generate_ai_schedule(
            profile=profile,
            goal=goal_key,
            library=catalog,
            complete=lambda prompt: complete_with_ollama(prompt, response_schema=WEEKLY_PLAN_SCHEMA),
        )
    except LocalAIServiceError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except WorkoutPlanError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    with action_storage.PLAN_LOCK:
        _sync_action_plan(email, new_plan)
        USER_SCHEDULES[email] = new_plan
    from backend.routers.progress import clear_auto_applied_baselines
    clear_auto_applied_baselines(email)
    active_days = sum(1 for d in new_plan if not d.get("is_rest") and d.get("exercises"))
    rest_days = 7 - active_days
    return {
        "success": True,
        "message": f"AI đã tạo thành công giáo án tuần cá nhân hóa ({active_days} ngày tập, {rest_days} ngày nghỉ)!",
        "schedule": new_plan,
    }


@router.post("/swap")
@action_storage.synchronized_plan
def swap_exercise(payload: ExerciseSwapRequest, request: Request):
    email = resolve_request_user_email(request) or "guest"
    schedule = deepcopy(get_user_schedule(email))
    catalog = get_catalog()
    
    target_day = next((d for d in schedule if d["day"].lower() == payload.day.lower()), None)
    if not target_day:
        raise HTTPException(status_code=404, detail="Không tìm thấy ngày trong tuần.")
    
    new_ex = next((ex for ex in catalog if ex["id"] == payload.new_exercise_id), None)
    if not new_ex:
        raise HTTPException(status_code=404, detail="Không tìm thấy bài tập mới trong thư viện.")
    
    exercises = target_day.get("exercises", [])
    index = payload.exercise_index
    candidates = range(len(exercises)) if index is None else [index]
    match = next((i for i in candidates if i < len(exercises) and
                  (_catalog_exercise(exercises[i], catalog) or {}).get("id") == payload.current_exercise_id), None)
    if match is None:
        raise HTTPException(status_code=400, detail="Không tìm thấy bài tập cần đổi trong ngày này.")

    other_ids = {
        ((_catalog_exercise(item, catalog) or {}).get("id") or item.get("id"))
        for i, item in enumerate(exercises)
        if i != match
    }
    if new_ex["id"] in other_ids:
        raise HTTPException(
            status_code=422,
            detail="Bài tập này đã có trong buổi tập hôm nay. Vui lòng chọn bài khác.",
        )

    profile = (_safe_load_profile(email) if email != "guest" else None) or {}
    try:
        equipment, injuries = planner_profile_filters(profile)
    except WorkoutPlanError:
        avail, injuries = extract_supported_profile_filters(profile)
        equipment = avail or set()
    if (new_ex["id"] == payload.current_exercise_id or injuries.intersection(new_ex["avoid_if"])
            or not equipment.issuperset(new_ex["equipment"])):
        raise HTTPException(status_code=422, detail="Bài thay thế không phù hợp với giới hạn hoặc dụng cụ hiện có.")

    current = exercises[match]
    prescribed = current.get("ai_alternative")
    if isinstance(prescribed, dict) and (_catalog_exercise(prescribed, catalog) or {}).get("id") == new_ex["id"]:
        previous = {key: value for key, value in current.items() if key != "ai_alternative"}
        previous["id"] = payload.current_exercise_id
        exercises[match] = {**prescribed, "id": new_ex["id"], "ai_alternative": previous}
    else:
        exercises[match] = {
            "id": new_ex["id"],
            "name": f"{new_ex['name']} ({new_ex['name_en']})",
            "sets": current.get("sets", 3),
            "reps": current.get("reps", 12),
            "rest_sec": current.get("rest_sec", 60),
            "primary_muscle": ", ".join(MUSCLES.get(m, m) for m in new_ex["primary_muscles"]),
            "secondary_muscle": ", ".join(MUSCLES.get(m, m) for m in new_ex["secondary_muscles"]),
            "equipment": ", ".join(EQUIPMENT.get(e, e) for e in new_ex["equipment"]) or "Bodyweight",
            "difficulty": new_ex["difficulty"],
            "substitute": current.get("name"),
        }

    _sync_action_plan(email, schedule)
    USER_SCHEDULES[email] = schedule
    from backend.routers.progress import clear_auto_applied_baselines
    clear_auto_applied_baselines(email)
    return {
        "success": True,
        "message": f"Đã đổi sang bài {new_ex['name']} thành công!",
        "day": target_day,
    }


@router.post("/reset")
@action_storage.synchronized_plan
def reset_schedule(request: Request):
    email = resolve_request_user_email(request) or "guest"
    ref_today = _today()
    default_plan = deepcopy(DEFAULT_WEEKLY_SCHEDULE)
    if email != "guest":
        user_prof = _safe_load_profile(email)
        target_days = extract_days_per_week(user_prof)
        if target_days is not None and target_days != 4:
            default_plan, _ = adjust_schedule_workout_days(
                default_plan,
                target_days,
                profile=user_prof,
                catalog=get_catalog(),
                min_editable_index=0,
            )
    _sync_action_plan(email, default_plan, today=ref_today)
    USER_SCHEDULES[email] = default_plan
    USER_WEEK_NUMBERS[email] = 1
    if email != "guest":
        action_storage.save_week_number(email, 1, today=ref_today, restructure_summary=None)
    from backend.routers.progress import clear_auto_applied_baselines
    clear_auto_applied_baselines(email)
    return {
        "success": True,
        "message": "Đã đặt lại lịch tập tuần mặc định.",
        "week_number": 1,
        "schedule": USER_SCHEDULES[email],
    }


@router.post("/next-week")
@action_storage.synchronized_plan
def advance_to_next_week(request: Request):
    """Advance user's weekly schedule to the next week using data-driven AI restructuring."""
    email = resolve_request_user_email(request) or "guest"
    ref_today = _today()
    current_schedule = get_user_schedule(email, today=ref_today)
    current_week = USER_WEEK_NUMBERS.get(email, 1)
    next_week_num = current_week + 1
    from backend.routers import progress
    workouts, evaluations = progress.read_progress_snapshot(email) if email != "guest" else ([], [])
    profile = _safe_load_profile(email) or {} if email != "guest" else {}
    new_schedule, summary = restructure_schedule_for_new_week(
        current_schedule,
        week_number=next_week_num,
        workouts=workouts,
        evaluations=evaluations,
        profile=profile,
        catalog=get_catalog(),
        reference_date=ref_today,
    )
    _sync_action_plan(email, new_schedule, today=ref_today)
    USER_SCHEDULES[email] = new_schedule
    USER_WEEK_NUMBERS[email] = next_week_num
    if email != "guest":
        action_storage.save_week_number(email, next_week_num, today=ref_today, restructure_summary=summary)
    from backend.routers.progress import clear_auto_applied_baselines
    clear_auto_applied_baselines(email)
    return {
        "success": True,
        "message": f"🎉 Đã chuyển sang Tuần {next_week_num} thành công! Lịch tập được xoay chuyển nhóm cơ để triệt tiêu xung đột cơ bắp cuối tuần - đầu tuần.",
        "week_number": next_week_num,
        "schedule": new_schedule,
        "restructure_summary": summary,
    }


@router.get("/template")
def get_sample_template():
    """Returns sample weekly workout plan template for download."""
    sample = deepcopy(DEFAULT_WEEKLY_SCHEDULE)
    return {
        "filename": "fitsense_plan_template.json",
        "template": sample,
    }


@router.post("/upload")
@action_storage.synchronized_plan
def upload_custom_plan(payload: PlanUploadRequest, request: Request):
    """Uploads and validates custom plan file (.json or .csv)."""
    email = resolve_request_user_email(request) or "guest"
    try:
        parsed = parse_uploaded_plan(payload.content.encode("utf-8"), payload.filename)
        if not parsed:
            raise ValueError("Không tìm thấy dữ liệu giáo án trong file.")
        parsed = _normalize_canonical_schedule(parsed)
        _sync_action_plan(email, parsed)
        USER_SCHEDULES[email] = parsed
        from backend.routers.progress import clear_auto_applied_baselines
        clear_auto_applied_baselines(email)
        return {
            "success": True,
            "message": f"Đã nạp giáo án từ file {payload.filename} thành công!",
            "schedule": parsed,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Lỗi đọc file giáo án: {str(exc)}")


def _parse_strict_int(value: Any, *, min_value: int, max_value: int, error_msg: str) -> int:
    if isinstance(value, bool):
        raise HTTPException(status_code=422, detail=error_msg)
    if isinstance(value, int):
        num = value
    elif isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
        num = int(value.strip())
    else:
        raise HTTPException(status_code=422, detail=error_msg)
    if num < min_value or num > max_value:
        raise HTTPException(status_code=422, detail=error_msg)
    return num


def _validate_reps(value: Any, exercise_label: str) -> int | str:
    error_msg = f"Bài '{exercise_label}': Reps phải từ 1–100 hoặc dạng thời gian 5s–300s (vd: 45s)."
    if isinstance(value, bool) or value is None:
        raise HTTPException(status_code=422, detail=error_msg)
    if isinstance(value, int):
        if 1 <= value <= 100:
            return value
        raise HTTPException(status_code=422, detail=error_msg)
    if isinstance(value, str):
        s = value.strip()
        if re.fullmatch(r"\d+", s):
            n = int(s)
            if 1 <= n <= 100:
                return str(n)
            raise HTTPException(status_code=422, detail=error_msg)
        match = re.fullmatch(r"(\d+)\s*s", s, flags=re.IGNORECASE)
        if match:
            n = int(match.group(1))
            if 5 <= n <= 300:
                return f"{n}s"
    raise HTTPException(status_code=422, detail=error_msg)


def _validate_manual_exercise(ex: dict[str, Any]) -> dict[str, Any]:
    cleaned = dict(ex)
    label = (cleaned.get("name") or "Bài tập").strip() or "Bài tập"
    cleaned["sets"] = _parse_strict_int(
        cleaned.get("sets"),
        min_value=1,
        max_value=10,
        error_msg=f"Bài '{label}': Sets phải là số nguyên từ 1 đến 10.",
    )
    cleaned["reps"] = _validate_reps(cleaned.get("reps"), label)
    raw_hold = cleaned.get("hold_seconds")
    cleaned["hold_seconds"] = (
        0
        if raw_hold is None or raw_hold == ""
        else _parse_strict_int(
            raw_hold,
            min_value=0,
            max_value=180,
            error_msg=f"Bài '{label}': Thời gian giữ (s) phải là số nguyên từ 0 đến 180.",
        )
    )
    raw_rest = cleaned.get("rest_sec")
    cleaned["rest_sec"] = (
        60
        if raw_rest is None or raw_rest == ""
        else _parse_strict_int(
            raw_rest,
            min_value=10,
            max_value=300,
            error_msg=f"Bài '{label}': Thời gian nghỉ (s) phải là số nguyên từ 10 đến 300.",
        )
    )
    return cleaned


@router.post("/update-day")
@action_storage.synchronized_plan
def update_single_day(payload: DayUpdateRequest, request: Request):
    """Updates focus, rest status, and exercises for a specific day."""
    email = resolve_request_user_email(request) or "guest"
    schedule = deepcopy(get_user_schedule(email))
    
    target_idx = None
    for idx, d in enumerate(schedule):
        if d["day"].lower() == payload.day.lower():
            target_idx = idx
            break
            
    if target_idx is None:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy ngày {payload.day}")

    # Ensure all exercises have a valid id, auto-matching catalog if needed
    catalog = get_catalog()
    cleaned_exercises = []
    if not payload.is_rest:
        for ex in payload.exercises:
            ex = _validate_manual_exercise(ex)
            ex_id = ex.get("id")
            ex_name = (ex.get("name") or "").strip().lower()
            
            # If ID is missing or marked custom, try fuzzy/name matching against catalog
            if not ex_id or ex_id == "custom":
                matched = next(
                    (c for c in catalog if 
                     c["name"].lower() == ex_name or 
                     c.get("name_en", "").lower() == ex_name or 
                     c["id"].lower() == ex_name or
                     c["name"].lower() in ex_name or
                     (len(ex_name) > 3 and ex_name in c["name"].lower())),
                    None
                )
                if matched:
                    ex["id"] = matched["id"]
                    if not ex.get("primary_muscle"):
                        ex["primary_muscle"] = matched.get("primary_muscles", ["Toàn thân"])[0]
                else:
                    ex["id"] = "custom"
            raw_eq = ex.get("equipment")
            if isinstance(raw_eq, list):
                ex["equipment"] = ", ".join(EQUIPMENT.get(e, e) for e in raw_eq) if raw_eq else "Bodyweight"
            elif not raw_eq:
                ex["equipment"] = "Bodyweight"
            for m_key in ("primary_muscle", "secondary_muscle"):
                m_val = ex.get(m_key)
                if isinstance(m_val, list):
                    ex[m_key] = ", ".join(MUSCLES.get(m, m) for m in m_val) if m_val else ""
                elif isinstance(m_val, str) and m_val in MUSCLES:
                    ex[m_key] = MUSCLES[m_val]
            cleaned_exercises.append(ex)
        
    existing_day = schedule[target_idx]
    canonical_day = existing_day["day"]
    updated_day = {
        "day": canonical_day,
        "focus": payload.focus or ("Nghỉ ngơi phục hồi" if payload.is_rest else "Buổi tập tùy chỉnh"),
        "is_rest": payload.is_rest,
        "is_completed": bool(existing_day.get("is_completed", False)),
        "ai_reason": "Chỉnh sửa thủ công bởi người dùng.",
        "exercises": [] if payload.is_rest else cleaned_exercises,
    }
    if existing_day.get("workout_status"):
        updated_day["workout_status"] = existing_day["workout_status"]
    if not payload.is_rest and existing_day.get("instant_deload_applied"):
        updated_day["instant_deload_applied"] = existing_day["instant_deload_applied"]
    schedule[target_idx] = updated_day
    _sync_action_plan(email, schedule)
    USER_SCHEDULES[email] = schedule
    from backend.routers.progress import clear_auto_applied_baselines
    clear_auto_applied_baselines(email)

    return {
        "success": True,
        "message": f"Đã lưu chỉnh sửa cho {payload.day}!",
        "day_data": schedule[target_idx],
        "schedule": schedule,
    }


@router.get("/check-recovery/{day}")
def check_day_recovery(day: str, request: Request):
    """Checks recovery warnings for a specific day."""
    email = resolve_request_user_email(request) or "guest"
    schedule = get_user_schedule(email)
    from backend.routers import progress

    with progress._PROGRESS_LOCK:
        progress.ensure_user_progress_loaded(email)
        history_snap = list(progress.WORKOUT_HISTORY)

    day_data = next((d for d in schedule if d["day"].lower() == day.lower()), None)
    if not day_data:
        return {"has_warnings": False, "warnings": []}

    warns = recovery_warnings(day_data, _today(), history_snap, schedule)
    return {
        "has_warnings": len(warns) > 0,
        "warnings": warns,
        "day": day_data["day"],
        "focus": day_data.get("focus", ""),
    }


_TIMED_EXERCISE_IDS = set(TIMED_EXERCISE_IDS) | {"wall_sit", "superman_hold", "hollow_body_hold"}


def _is_timed_exercise_id(ex_id: str | None) -> bool:
    slug = str(ex_id or "").strip().lower()
    return slug in _TIMED_EXERCISE_IDS or any(tok in slug for tok in ("plank", "hold", "wall_sit"))


def _is_timed_reps_value(reps_val: Any) -> bool:
    return bool(re.search(r"^\d+\s*(s|sec|giây)\b", str(reps_val or "").strip(), re.I))


def _apply_replacement_fields(old_ex: dict, rep: dict, substitute_note: str) -> dict[str, Any]:
    new_ex = deepcopy(old_ex)
    for stale_key in ("paused", "pause_reason", "injury_swap_origin"):
        new_ex.pop(stale_key, None)
    rep_id = rep.get("id")
    rep_name = rep.get("name") or rep.get("name_vi") or rep_id
    new_ex["id"] = rep_id
    new_ex["name"] = f"{rep_name} ({rep['name_en']})" if rep.get("name_en") else rep_name
    if rep.get("primary_muscles"):
        pm = rep["primary_muscles"]
        new_ex["primary_muscle"] = (
            ", ".join(MUSCLES.get(m, m) for m in pm) if isinstance(pm, list) else MUSCLES.get(pm, pm)
        )
    sm = rep.get("secondary_muscles") or []
    new_ex["secondary_muscle"] = (
        ", ".join(MUSCLES.get(m, m) for m in sm) if isinstance(sm, list) else MUSCLES.get(sm, sm)
    ) or "Không"
    eq = rep.get("equipment")
    if eq:
        new_ex["equipment"] = (
            ", ".join(EQUIPMENT.get(e, e) for e in eq) if isinstance(eq, list) else EQUIPMENT.get(eq, eq)
        )
    else:
        new_ex["equipment"] = "Bodyweight"
    new_ex["difficulty"] = rep.get("difficulty", old_ex.get("difficulty", "Beginner"))
    was_timed = _is_timed_reps_value(old_ex.get("reps"))
    is_now_timed = _is_timed_exercise_id(rep_id)
    if was_timed and not is_now_timed:
        new_ex["reps"] = "12"
        new_ex.pop("hold_seconds", None)
    elif not was_timed and is_now_timed:
        new_ex["reps"] = "30s"
    steps = rep.get("steps") or []
    if steps and str(steps[0]).strip():
        new_ex["form_tip"] = str(steps[0]).strip()
    else:
        new_ex.pop("form_tip", None)
    new_ex["substitute"] = substitute_note
    return new_ex


def _repair_auto_duplicate_exercises(
    schedule: list[dict[str, Any]],
    profile_data: dict[str, Any],
    catalog: list[dict[str, Any]],
) -> bool:
    """Repair same-day duplicate exercises created by automatic profile/weekly replacements."""
    available, limits = extract_supported_profile_filters(profile_data)
    repaired = False
    for day in schedule:
        if (
            day.get("is_rest")
            or not day.get("exercises")
            or day.get("is_completed")
            or day.get("workout_status") in {"completed", "in_progress"}
        ):
            continue
        exercises = day.get("exercises", [])
        day_used_ids = {
            str(e.get("id") or "").strip().lower()
            for e in exercises
            if e.get("id")
        }
        seen_ids: set[str] = set()
        fixed_exercises: list[dict[str, Any]] = []
        for ex in exercises:
            eid = str(ex.get("id") or "").strip().lower()
            sub = str(ex.get("substitute") or "")
            is_auto_sub = sub.startswith("Thay thế cho ") or sub.startswith("Thay ")
            if eid and eid in seen_ids and is_auto_sub:
                orig_name = ""
                if sub.startswith("Thay thế cho "):
                    orig_name = sub[len("Thay thế cho "):].split(" do ", 1)[0].strip()
                source_ex = (
                    (resolve_exercise(orig_name, catalog) if orig_name else None)
                    or resolve_exercise(eid, catalog)
                    or ex
                )
                reps = compatible_replacements(
                    source_ex,
                    catalog,
                    available_equipment=available,
                    limitations=limits,
                    exclude_ids=day_used_ids,
                    day_focus=day.get("focus", ""),
                )
                if reps:
                    rep = reps[0]
                    rep_key = str(rep["id"]).strip().lower()
                    day_used_ids.add(rep_key)
                    seen_ids.add(rep_key)
                    fixed_exercises.append(_apply_replacement_fields(ex, rep, sub))
                repaired = True
            else:
                if eid:
                    seen_ids.add(eid)
                fixed_exercises.append(ex)
        day["exercises"] = fixed_exercises
    return repaired


def compute_profile_realignment(
    schedule: list[dict[str, Any]],
    profile_data: dict[str, Any],
    *,
    catalog: list[dict[str, Any]] | None = None,
    today: date | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Compute weekly plan realignment against profile filters without mutating inputs or disk."""
    available, limits = extract_supported_profile_filters(profile_data)
    target_days = extract_days_per_week(profile_data)
    updated_schedule = deepcopy(schedule)
    if not limits and available is None and target_days is None:
        return updated_schedule, []

    ref_today = today or _today()
    active_catalog = catalog if catalog is not None else get_catalog()
    changes: list[str] = []

    for day in updated_schedule:
        if (
            day.get("is_rest")
            or not day.get("exercises")
            or day.get("is_completed")
            or day.get("workout_status") in {"completed", "in_progress"}
        ):
            continue
        day_exercises = day.get("exercises", [])
        inspected: list[tuple[dict[str, Any], dict[str, Any] | None, set[str], set[str]]] = []
        used_ids: set[str] = set()
        for ex in day_exercises:
            cat_ex = resolve_exercise(ex.get("id") or ex.get("name", ""), active_catalog)
            avoid_tags = set(cat_ex.get("avoid_if", [])) if cat_ex else set()
            req_equip = set(cat_ex.get("equipment", [])) if cat_ex else set()
            injury_conflicts = avoid_tags & limits
            missing_equip = (req_equip - available) if (available is not None and cat_ex) else set()
            inspected.append((ex, cat_ex, injury_conflicts, missing_equip))
            if not injury_conflicts and not missing_equip:
                eid = str((cat_ex or ex).get("id") or "").strip().lower()
                if eid:
                    used_ids.add(eid)

        new_exercises: list[dict[str, Any]] = []
        for idx, (ex, cat_ex, injury_conflicts, missing_equip) in enumerate(inspected):
            if injury_conflicts or missing_equip:
                old_name = ex.get("name", ex.get("id"))
                reasons: list[str] = []
                if injury_conflicts:
                    conflict_labels = ", ".join(INJURIES.get(c, c).lower() for c in sorted(injury_conflicts))
                    reasons.append(f"hạn chế {conflict_labels}")
                if missing_equip:
                    equip_labels = ", ".join(EQUIPMENT.get(e, e) for e in sorted(missing_equip))
                    reasons.append(f"thiếu dụng cụ ({equip_labels})")
                reason_text = " và ".join(reasons)

                day_focus = day.get("focus", "")
                reps = compatible_replacements(
                    cat_ex or ex,
                    active_catalog,
                    available_equipment=available,
                    limitations=limits,
                    exclude_ids=used_ids,
                    day_focus=day_focus,
                )
                if not reps and available and injury_conflicts:
                    reps = compatible_replacements(
                        cat_ex or ex,
                        active_catalog,
                        limitations=limits,
                        exclude_ids=used_ids,
                        day_focus=day_focus,
                    )
                if not reps and (injury_conflicts or missing_equip):
                    orig_id = str((cat_ex or ex).get("id") or "").strip().lower()
                    cross_candidates = [
                        c for c in active_catalog
                        if isinstance(c, dict) and c.get("id")
                        and str(c["id"]).strip().lower() != orig_id
                        and str(c["id"]).strip().lower() not in used_ids
                        and limits.isdisjoint(c.get("avoid_if") or [])
                        and (available is None or set(c.get("equipment") or []).issubset(available))
                    ]
                    if cross_candidates:
                        cross_candidates.sort(
                            key=lambda c: (
                                0 if c.get("difficulty") == "Beginner" else 1,
                                len(c.get("equipment") or []),
                                c.get("name", ""),
                            )
                        )
                        reps = [cross_candidates[0]]
                if reps:
                    rep = reps[0]
                    rep_id_key = str(rep.get("id") or "").strip().lower()
                    if rep_id_key:
                        used_ids.add(rep_id_key)
                    rep_name = rep.get("name") or rep.get("name_vi") or rep.get("id")
                    new_ex = _apply_replacement_fields(
                        ex, rep, f"Thay thế cho {old_name} do {reason_text}"
                    )
                    new_exercises.append(new_ex)
                    changes.append(f"{day['day']}: '{old_name}' ➔ '{rep_name}' ({reason_text})")
                else:
                    remaining_kept = any(
                        not rem_inj and not rem_eq and not rem_ex.get("paused")
                        for rem_ex, _, rem_inj, rem_eq in inspected[idx + 1 :]
                    )
                    if any(not e.get("paused") for e in new_exercises) or remaining_kept:
                        changes.append(f"{day['day']}: Bỏ '{old_name}' ({reason_text}, đã đủ bài thay thế)")
                    elif injury_conflicts or missing_equip:
                        day["is_rest"] = True
                        day["ai_reason"] = f"Chuyển sang ngày nghỉ vì ({reason_text})."
                        changes.append(f"{day['day']}: Bỏ '{old_name}' ({reason_text}, chuyển ngày nghỉ)")
                    else:
                        new_exercises.append(ex)
            else:
                if ex.get("paused"):
                    unpaused = deepcopy(ex)
                    for stale_key in ("paused", "pause_reason", "injury_swap_origin"):
                        unpaused.pop(stale_key, None)
                    new_exercises.append(unpaused)
                    old_name = ex.get("name", ex.get("id"))
                    changes.append(f"{day['day']}: Mở lại '{old_name}' (đã phù hợp hồ sơ mới)")
                else:
                    new_exercises.append(ex)
        if not day.get("is_rest") and not any(not e.get("paused") for e in new_exercises):
            fallback_cand = next(
                (
                    c for c in active_catalog
                    if isinstance(c, dict) and c.get("id")
                    and str(c["id"]).strip().lower() not in used_ids
                    and limits.isdisjoint(c.get("avoid_if") or [])
                    and (available is None or set(c.get("equipment") or []).issubset(available))
                ),
                None,
            )
            if fallback_cand:
                new_exercises = [_apply_replacement_fields({"sets": 3, "reps": "12", "rest_sec": 45}, fallback_cand, "Bài tập an toàn phù hợp hồ sơ")]
                used_ids.add(str(fallback_cand["id"]).strip().lower())
                changes.append(f"{day['day']}: Bổ sung '{fallback_cand['name']}' (thay buổi trống an toàn)")
            else:
                new_exercises = []
                day["is_rest"] = True
                day["ai_reason"] = "Chuyển sang ngày nghỉ vì chưa còn bài phù hợp với hồ sơ."
        day["exercises"] = new_exercises

    if target_days is not None:
        updated_schedule, day_changes = adjust_schedule_workout_days(
            updated_schedule,
            target_days,
            profile=profile_data,
            catalog=active_catalog,
            min_editable_index=ref_today.weekday(),
        )
        changes.extend(day_changes)

    return updated_schedule, changes


@action_storage.synchronized_plan
def realign_schedule_with_profile(email: str, profile_data: dict) -> list[str]:
    """Realigns user's active weekly plan with injury limits, equipment, and upcoming days_per_week."""
    ref_today = _today()
    current_schedule = get_user_schedule(email, today=ref_today)
    catalog = get_catalog()
    schedule, changes = compute_profile_realignment(
        current_schedule,
        profile_data,
        catalog=catalog,
        today=ref_today,
    )
    if changes:
        _sync_action_plan(email, schedule, today=ref_today)
        USER_SCHEDULES[email] = schedule
        from backend.routers.progress import clear_auto_applied_baselines
        clear_auto_applied_baselines(email)
    return changes


@router.post("/start-day-workout")
@action_storage.synchronized_plan
def start_day_workout(payload: StartDayWorkoutRequest, request: Request):
    """Starts a workout day, copying it to today and AI-rescheduling remaining days if out-of-order."""
    email = resolve_request_user_email(request) or "guest"
    schedule = get_user_schedule(email)
    today = _today()
    today_name = DAYS[today.weekday()]
    
    source = next((d for d in schedule if d["day"].lower() == payload.source_day.lower()), None)
    if not source:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy buổi tập {payload.source_day}")
    if source.get("is_rest") or not source.get("exercises"):
        raise HTTPException(status_code=400, detail=f"Ngày {payload.source_day} là ngày nghỉ hoặc chưa có bài tập.")
        
    if any(ex.get('paused') for ex in source['exercises']):
        raise HTTPException(409, 'Buổi tập có bài tạm ngừng. Hãy điều chỉnh lịch trước khi bắt đầu.')

    try:
        updated_schedule, active_workout, method = start_actual_workout(
            schedule, source["day"], today, use_ai=payload.use_ai
        )
        _add_catalog_ids(active_workout, get_catalog())
        _sync_action_plan(email, updated_schedule)
        USER_SCHEDULES[email] = updated_schedule
        from backend.routers.progress import clear_auto_applied_baselines
        clear_auto_applied_baselines(email)
        is_rearranged = (source["day"] != today_name)
        message = (
            f"Đã bắt đầu tập giáo án {source['day']} thay cho hôm nay ({today_name})! AI đã tự động sắp xếp lại các ngày còn lại trong tuần ({method})."
            if is_rearranged
            else f"Đã kích hoạt buổi tập hôm nay ({today_name}) thành công!"
        )
        return {
            "success": True,
            "rearranged": is_rearranged,
            "replan_method": method,
            "message": message,
            "schedule": updated_schedule,
            "active_workout": active_workout,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Lỗi khởi động buổi tập: {str(exc)}")


