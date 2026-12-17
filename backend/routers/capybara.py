"""Capybara Workout Mascot Companion Router."""

import logging
import random
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from secrets import token_urlsafe
from time import monotonic
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field, StringConstraints, computed_field

from backend import weekly_action_storage
from backend.routers import planner, progress
from backend.routers.auth import load_users, resolve_authenticated_session, sync_user_display_name
from src.capybara_actions import (
    ActionError,
    adjust_schedule_exercises,
    apply_instant_deload,
    move_workout_day,
    restore_exercises_for_recovered_injury,
    swap_exercise_for_injury,
)
from src.muscle_recovery import compute_muscle_recovery
from src.adaptive_weekly_plan import generate_next_week_schedule
from src.capybara_agent import (
    Action,
    CapybaraReply,
    IntentParams,
    Skill,
    extract_unsupported_equipment,
    requested_schedule_day,
    requests_preview_confirmation,
    respond_to_message,
)
from src.capybara_coaching import review_workout_exercises, schedule_rest_days, weekly_review, workout_brief
from src.exercise_library import FALLBACK_PAIN_MUSCLES, INJURIES, MUSCLES, PAIN_REGION_LABELS, resolve_exercise
from src.local_ai import LocalAIServiceError
from src.capybara_history import (
    append_chat_exchange,
    clear_chat_history,
    load_chat_history,
    normalize_user_email,
    save_chat_history,
    user_history_key,
)
from src.capybara_widget import CAPY_SVG_HAPPY, CAPY_SVG_SAD
from src.progress_analytics import compute_streak
from src.planner_generation import (
    apply_profile_injury_change,
    apply_profile_patch,
    extract_supported_profile_filters,
    planner_profile_filters,
)
from src.profile import load_profile, save_profile
from src.workout_planner import WorkoutPlanError

logger = logging.getLogger("fitsense.capybara")
router = APIRouter(prefix="/api/capybara", tags=["Capybara Mascot"])

QUOTES_PENDING = [
    "Hôm nay bạn chưa rèn luyện đó nha! Hãy cùng tôi khởi động làm vài hiệp Calisthenics nào! 🦫✨",
    "Kỷ luật là cầu nối giữa mục tiêu và thành tựu! Chỉ 15 phút hôm nay thôi! 💪",
    "Một buổi tập nhỏ cũng tốt hơn việc ngồi im cả ngày! Bắt đầu ngay nhé! 🔥",
    "Capybara đang chờ bạn vào phòng tập nè, đừng để chuỗi streak bị ngắt nha! 🥺",
    "Uống một ngụm nước và chuẩn bị vào thảm nào, bạn làm được mà! 💧",
]

QUOTES_DONE = [
    "Tuyệt vời quá! Bạn đã hoàn thành buổi tập hôm nay, Capybara rất tự hào về bạn! 🥰🍊",
    "Cơ bắp đang phát triển và phục hồi! Nhớ bổ sung nước và dinh dưỡng nhé! 🥗🥛",
    "Phong độ tuyệt đỉnh! Chuỗi rèn luyện của bạn đang rất ấn tượng đấy! 🔥✨",
    "Nghỉ ngơi thật tốt để ngày mai tiếp tục bứt phá giới hạn nha bạn tôi ơi! 🛌⚡",
]

QUOTES_PARTIAL = [
    "Bạn đã khởi động buổi tập hôm nay rồi! Tập thêm để đạt ≥50% hoặc ≥10 phút và ghi nhận chuỗi streak nhé! 🦫🔥",
    "Bước đầu rất tốt rồi! Hoàn thành đủ ≥50% bài tập hôm nay là chuỗi streak sẽ được tính ngay! 💪✨",
    "Cố thêm chút nữa bạn ơi! Đạt ≥50% bài tập hoặc ≥10 phút hôm nay để Capybara chúc mừng chuỗi streak nha! 🍊🏁",
]


def _is_positive_metric(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and val > 0


def _has_partial_workout_today(
    history: list[dict[str, Any]],
    reference_date: date | None = None,
) -> bool:
    today_iso = (reference_date or date.today()).isoformat()
    for record in history:
        if not isinstance(record, dict) or record.get("status") == "abandoned":
            continue
        actual_date = record.get("actual_date")
        completed_at = record.get("completed_at")
        matches_today = actual_date == today_iso or (
            not actual_date and isinstance(completed_at, str) and completed_at[:10] == today_iso
        )
        if not matches_today:
            continue
        reps = record.get("completed_reps", record.get("reps", record.get("actual_reps")))
        duration = record.get("active_seconds", record.get("duration_sec", record.get("duration_seconds")))
        if _is_positive_metric(reps) or _is_positive_metric(duration):
            return True
        exercises = record.get("exercises")
        if isinstance(exercises, list) and any(
            isinstance(sub, dict)
            and (
                _is_positive_metric(sub.get("reps", sub.get("actual_reps")))
                or _is_positive_metric(sub.get("duration_sec", sub.get("duration_seconds")))
            )
            for sub in exercises
        ):
            return True
    return False


@router.get("/status")
def get_capybara_status(request: Request = None):
    _, history_snap, _, _ = progress._resolve_progress_lists_for_request(request)
    worked_out = compute_streak(history_snap)["has_worked_out_today"]
    if worked_out:
        quotes = QUOTES_DONE
    elif _has_partial_workout_today(history_snap):
        quotes = QUOTES_PARTIAL
    else:
        quotes = QUOTES_PENDING
    quote = random.choice(quotes)
    mood = "happy" if worked_out else "reminder"
    svg = CAPY_SVG_HAPPY if worked_out else CAPY_SVG_SAD

    return {
        "mood": mood,
        "has_worked_out_today": worked_out,
        "quote": quote,
        "svg": svg,
        "all_quotes": quotes,
    }


class CapybaraChatRequest(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class CapybaraChatResponse(CapybaraReply):
    persisted: bool = True
    persistence_error: str | None = None
    applied: bool | None = None
    diff: dict[str, Any] | None = None
    action_result: dict[str, Any] | None = None
    preview: dict[str, Any] | None = None

    @computed_field
    @property
    def action_required(self) -> bool:
        return (
            self.action is not None
            or self.preview is not None
            or (self.skill == "rest_days" and self.applied is True and bool(self.action_result))
        )

    @computed_field
    @property
    def mood(self) -> Literal["happy", "worried", "thinking"]:
        if self.intent == "INJURY_REPORT":
            return "worried"
        if self.intent == "RESCHEDULE_DELOAD":
            return "thinking"
        return "happy"


class CapybaraHistorySaveRequest(BaseModel):
    messages: list[dict[str, Any]] = Field(default_factory=list, max_length=200)


def _resolve_client_user(
    request: Request,
    expected_user: str | None = None,
    *,
    require_auth: bool = False,
) -> str | None:
    """Resolve user email strictly from the client's authenticated session token."""
    email, _ = resolve_authenticated_session(request)
    expected_normalized = normalize_user_email(expected_user)

    if not email:
        if require_auth or expected_normalized:
            raise HTTPException(
                status_code=401,
                detail="Phiên đăng nhập không hợp lệ hoặc đã hết hạn. Vui lòng đăng nhập lại.",
            )
        return None

    if expected_normalized and expected_normalized != email:
        logger.warning(
            "Session user mismatch rejected: expected=%s session=%s",
            user_history_key(expected_normalized)[:12],
            user_history_key(email)[:12],
        )
        raise HTTPException(
            status_code=409,
            detail="Tài khoản trên phiên hiện tại đã thay đổi. Thao tác bị hủy để bảo vệ dữ liệu.",
        )

    return email


@dataclass
class PlanDraft:
    id: str
    expires_at: float
    issued_date: date
    next_week: bool
    original: list[dict[str, Any]]
    updated: list[dict[str, Any]]
    changes: list[dict[str, Any]]
    action: Action | None
    params: IntentParams
    skill: Skill | None = None
    profile_original: dict[str, Any] | None = None
    profile_updated: dict[str, Any] | None = None
    profile_change_label: str | None = None
    profile_changes: list[str] = field(default_factory=list)
    realign_changes: list[str] = field(default_factory=list)
    preview_title: str | None = None


class PlanDecision(BaseModel):
    draft_id: Annotated[str, StringConstraints(min_length=20, max_length=64)]
    apply: bool


_PENDING_PLANS: dict[str, PlanDraft] = {}
_REST_CONTEXT: dict[str, tuple[float, IntentParams]] = {}
_MOVE_CONTEXT: dict[str, tuple[float, IntentParams]] = {}
_DRAFT_TTL = 600


def _remember(mapping, token, value):
    mapping.pop(token, None)
    if len(mapping) >= 256:
        del mapping[next(iter(mapping))]
    mapping[token] = value


def _monday(day):
    return day - timedelta(days=day.weekday())


def _target_schedule(email, today, next_week):
    current = planner.get_user_schedule(email)
    if not next_week:
        return current
    saved = weekly_action_storage.read_plan(email, _monday(today) + timedelta(days=7))
    return saved if saved is not None else generate_next_week_schedule(
        current, week_number=planner.USER_WEEK_NUMBERS.get(email, 1) + 1,
    )


def _describe_day(day):
    if day.get("is_rest"):
        return "Nghỉ"
    return ", ".join(
        f"{exercise.get('name') or exercise.get('id') or 'Bài tập'}"
        f"{' (tạm ngừng)' if exercise.get('paused') else ''}"
        for exercise in day["exercises"]
    ) or "Buổi trống"


def _describe_change(change):
    name = change["target_day"]
    if "old_day" in change:
        return f"{name}: {_describe_day(change['old_day'])} → {_describe_day(change['new_day'])}"
    old = change["old_exercise"]
    new = change.get("new_exercise")
    original = old.get("name") or old.get("id") or "Bài tập"
    if not new:
        status = change.get("status")
        if status == "skip_today":
            label = "Bỏ khỏi buổi hôm nay"
        elif status == "removed":
            label = "Bỏ khỏi buổi tập"
        else:
            label = "Tạm ngừng"
        return f"{name}: {original} → {label}"
    replacement = new.get("name") or new.get("id") or original
    status = change.get("status")
    if status == "restored":
        return f"{name}: Khôi phục {replacement} (thay {original})"
    if status == "replaced":
        if change.get("swap_tier") == "cross_region":
            return f"{name}: {original} → {replacement} (đổi bài bổ trợ an toàn ngoài vùng đau)"
        return f"{name}: {original} → {replacement}"
    return f"{name}: {original}, {old.get('reps')} → {new.get('reps')} rep"


def _describe_preview(draft: PlanDraft) -> dict:
    lines: list[str] = []
    if draft.profile_changes:
        lines.extend(f"Hồ sơ: {item}" for item in draft.profile_changes)
    elif draft.profile_change_label:
        lines.append(f"Hồ sơ: {draft.profile_change_label}")
    lines.extend(_describe_change(change) for change in draft.changes)
    if draft.realign_changes:
        lines.extend(f"Lịch tuần: {item}" for item in draft.realign_changes)
    payload: dict[str, Any] = {"id": draft.id, "changes": lines}
    if draft.preview_title:
        payload["title"] = draft.preview_title
    return payload


def _default_profile_for_capybara(email: str) -> dict[str, Any]:
    display_name = "FitSense Athlete"
    try:
        user_rec = load_users().get((email or "").strip().lower())
        if isinstance(user_rec, dict) and str(user_rec.get("name") or "").strip():
            display_name = str(user_rec["name"]).strip()
    except HTTPException:
        pass
    return {
        "name": display_name,
        "email": email,
        "age": 22,
        "gender": "Nam",
        "height_cm": 170.0,
        "weight_kg": 65.0,
        "days_per_week": 4,
        "session_duration_minutes": 45,
        "goal": "Tăng cơ & Sức mạnh",
        "fitness_level": "Beginner (Người mới bắt đầu)",
        "environment": "Tại nhà (Home Workout)",
        "restrictions": ["Không có hạn chế nào (Thể trạng hoàn toàn khỏe mạnh)"],
        "equipment": ["Không có dụng cụ (Chỉ tập Bodyweight)"],
    }


def _safe_filters_for_capybara(raw_profile: dict[str, Any] | None) -> tuple[set[str], set[str]]:
    if not isinstance(raw_profile, dict):
        return set(), set()
    try:
        equipment, limits = planner_profile_filters(raw_profile)
    except WorkoutPlanError:
        avail, limits = extract_supported_profile_filters(raw_profile)
        equipment = avail if avail is not None else set()
    return equipment, limits


def _preview_chat_action(email, token, reply, today, raw_message: str = ""):
    params = reply.params
    summary = "Capy đã chuẩn bị thay đổi. Bạn xem trước rồi chọn Áp dụng nhé."
    next_week = False
    profile_original: dict[str, Any] | None = None
    profile_updated: dict[str, Any] | None = None
    profile_change_label: str | None = None
    profile_changes: list[str] = []
    realign_changes: list[str] = []
    preview_title: str | None = None
    if reply.skill == "rest_days":
        has_specific_days = bool(params.train_days or params.specific_rest_days)
        needs_single_rest_day = not has_specific_days and params.rest_days == 1 and not params.rest_day
        if (params.rest_days is None and not has_specific_days) or params.week is None or needs_single_rest_day:
            with weekly_action_storage.PLAN_LOCK:
                _remember(_REST_CONTEXT, token, (monotonic() + _DRAFT_TTL, params))
            if params.rest_days is None and not has_specific_days:
                return {"reply": "Bạn muốn nghỉ bao nhiêu ngày mỗi tuần hoặc muốn tập những ngày nào? 🦫✨"}
            if params.week is None:
                if params.train_days:
                    question = f"Bạn muốn chỉ tập {', '.join(params.train_days)} và nghỉ các ngày còn lại. Áp dụng tuần này hay tuần sau?"
                elif params.specific_rest_days:
                    question = f"Bạn muốn nghỉ {', '.join(params.specific_rest_days)}. Áp dụng tuần này hay tuần sau?"
                else:
                    question = f"Bạn muốn nghỉ {params.rest_days} ngày. Áp dụng tuần này hay tuần sau?"
                    if needs_single_rest_day:
                        question += " Bạn muốn giữ ngày nào để nghỉ?"
                return {"reply": f"{question} 🦫✨"}
            return {"reply": "Bạn muốn giữ ngày nào để nghỉ? 🦫✨"}
        next_week = params.week == "next"

    with weekly_action_storage.PLAN_LOCK:
        schedule = _target_schedule(email, today, next_week)
        if reply.skill in {"shoulder_today", "legs_today"}:
            updated, changes, summary = review_workout_exercises(
                schedule, planner.get_catalog(), today, legs=reply.skill == "legs_today",
            )
        elif reply.skill == "rest_days":
            monday = _monday(today) + (timedelta(days=7) if next_week else timedelta())
            history, _ = progress.read_progress_snapshot(email)
            updated, changes = schedule_rest_days(
                schedule,
                params.rest_days,
                params.rest_day,
                0 if next_week else today.weekday(),
                monday,
                history,
                train_days=params.train_days,
                specific_rest_days=params.specific_rest_days,
            )
            week_label = "Tuần sau" if next_week else "Tuần này"
            actual_train_days = [d["day"] for d in updated if not d.get("is_rest")]
            actual_rest_count = sum(bool(d.get("is_rest")) for d in updated)
            if params.train_days:
                locked_past = [d for d in actual_train_days if d not in params.train_days]
                if locked_past:
                    summary = (
                        f"{week_label} ({monday:%d/%m}) giữ nguyên ngày đã qua ({', '.join(locked_past)}), "
                        f"các ngày còn lại tập {', '.join(params.train_days)} "
                        f"(tổng {len(actual_train_days)} buổi tập, {actual_rest_count} ngày nghỉ). Bạn xem các buổi thay đổi bên dưới nhé."
                    )
                else:
                    summary = (
                        f"{week_label} ({monday:%d/%m}) sẽ chỉ tập {', '.join(actual_train_days)} "
                        f"và nghỉ {actual_rest_count} ngày còn lại. Bạn xem các buổi thay đổi bên dưới nhé."
                    )
            elif params.specific_rest_days:
                summary = (
                    f"{week_label} ({monday:%d/%m}) sẽ nghỉ {', '.join(params.specific_rest_days)}. "
                    "Bạn xem các buổi thay đổi bên dưới nhé."
                )
            elif params.rest_days == 7:
                summary = (
                    f"{week_label} ({monday:%d/%m}) sẽ chuyển toàn bộ các ngày còn lại sang nghỉ ngơi phục hồi. "
                    "Bạn xem các buổi thay đổi bên dưới nhé."
                )
            else:
                summary = f"{week_label} ({monday:%d/%m}) sẽ có {actual_rest_count} ngày nghỉ. Bạn xem các buổi thay đổi bên dưới nhé."

            raw_profile = load_profile(email)
            has_real_profile = isinstance(raw_profile, dict) and any(
                k in raw_profile for k in ("restrictions", "email", "fitness_level")
            )
            desired_workout_count = (
                len(params.train_days) if params.train_days
                else (7 - params.rest_days if params.rest_days is not None else len(actual_train_days))
            )
            will_sync_profile = (
                has_real_profile
                and 2 <= desired_workout_count <= 6
                and desired_workout_count != raw_profile.get("days_per_week")
            )
            if will_sync_profile:
                profile_original = deepcopy(raw_profile)
                profile_updated = {**deepcopy(raw_profile), "days_per_week": desired_workout_count}
                profile_change_label = f"Cập nhật mục tiêu {desired_workout_count} ngày tập/tuần trong Hồ sơ"
                if params.train_days and locked_past:
                    summary = (
                        f"{week_label} ({monday:%d/%m}) giữ nguyên ngày đã qua ({', '.join(locked_past)}), "
                        f"các ngày còn lại tập {', '.join(params.train_days)} "
                        f"(tuần này tổng {len(actual_train_days)} buổi tập, {actual_rest_count} ngày nghỉ; "
                        f"Hồ sơ đồng bộ mục tiêu {desired_workout_count} buổi/tuần). Bạn xem các buổi thay đổi bên dưới nhé."
                    )
        elif reply.action == "swap_exercise_for_injury":
            raw_profile = load_profile(email)
            equipment, limits = _safe_filters_for_capybara(raw_profile)
            catalog = planner.get_catalog()
            max_diff = raw_profile.get("fitness_level") if isinstance(raw_profile, dict) else None
            updated, changes = swap_exercise_for_injury(
                schedule,
                params.joint,
                catalog,
                today.weekday(),
                equipment,
                limits,
                affected_muscles=FALLBACK_PAIN_MUSCLES.get(params.joint),
                max_difficulty=max_diff,
            )
            has_real_profile = isinstance(raw_profile, dict) and any(
                k in raw_profile for k in ("restrictions", "email", "fitness_level")
            )
            if has_real_profile and params.joint in INJURIES:
                cand_profile, profile_changed, label = apply_profile_injury_change(
                    raw_profile, params.joint, mode="add",
                )
                if profile_changed:
                    profile_original = deepcopy(raw_profile)
                    profile_updated = cand_profile
                    profile_change_label = label
            pain_muscles = FALLBACK_PAIN_MUSCLES.get(params.joint, frozenset())
            past_conflicts = [
                d["day"] for idx, d in enumerate(schedule[:today.weekday()])
                if not d.get("is_rest") and any(
                    (cat := resolve_exercise(ex.get("id") or ex.get("name", ""), catalog))
                    and (params.joint in (cat.get("avoid_if") or []) or not pain_muscles.isdisjoint((cat.get("primary_muscles") or []) + (cat.get("secondary_muscles") or [])))
                    for ex in d.get("exercises", [])
                )
            ]
            if changes and profile_updated is not None:
                summary = "Capy đã chuẩn bị cập nhật hạn chế vào Hồ sơ và thay thế các bài ảnh hưởng từ hôm nay đến cuối tuần. Bạn xem trước rồi chọn Áp dụng nhé."
            elif not changes and profile_updated is not None:
                summary = "Từ hôm nay đến cuối tuần lịch hiện tại đã an toàn, nhưng Capy đề xuất lưu hạn chế vào Hồ sơ để bảo vệ các tuần sau. Bạn bấm Áp dụng nhé."
            if past_conflicts and (changes or profile_updated is not None):
                summary += f" (Các ngày đã qua như {', '.join(past_conflicts)} giữ nguyên theo lịch sử.)"
        elif reply.action == "remove_injury_restriction":
            if params.joint not in INJURIES:
                label = PAIN_REGION_LABELS.get(params.joint or "", params.joint or "vùng này").lower()
                return {
                    "applied": False,
                    "action": None,
                    "reply": f"Tuyệt vời! Vùng {label} đã ổn thì bạn có thể quay lại tập nhẹ nhàng theo lịch nhé. 🦫✨",
                }
            raw_profile = load_profile(email)
            equipment, limits = _safe_filters_for_capybara(raw_profile)
            has_real_profile = isinstance(raw_profile, dict) and any(
                k in raw_profile for k in ("restrictions", "email", "fitness_level")
            )
            if has_real_profile:
                cand_profile, profile_changed, label = apply_profile_injury_change(
                    raw_profile, params.joint, mode="remove",
                )
                if profile_changed:
                    profile_original = deepcopy(raw_profile)
                    profile_updated = cand_profile
                    profile_change_label = label
            remaining_limits = limits - {params.joint}
            updated, changes = restore_exercises_for_recovered_injury(
                schedule, params.joint, planner.get_catalog(), today.weekday(), equipment,
                remaining_limits=remaining_limits,
            )
            if not profile_updated and not changes:
                joint_label = INJURIES.get(params.joint, params.joint).lower()
                return {
                    "applied": False,
                    "action": None,
                    "reply": f"Tuyệt vời! Hồ sơ hiện không ghi nhận hạn chế {joint_label}, bạn có thể quay lại tập nhẹ nhàng theo lịch nhé. 🦫✨",
                }
            if profile_updated is not None and changes:
                summary = "Tuyệt vời! Capy đề xuất gỡ hạn chế khỏi Hồ sơ và khôi phục các bài tập cũ trong tuần. Bạn xem trước rồi chọn Áp dụng nhé."
            elif profile_updated is not None:
                summary = "Tuyệt vời! Capy đã chuẩn bị gỡ hạn chế khỏi Hồ sơ của bạn. Bạn xem trước rồi chọn Áp dụng nhé."
        elif reply.action == "move_workout_day":
            updated, changes = move_workout_day(schedule, params.from_day, params.to_day)
        elif reply.action == "apply_instant_deload":
            updated, changes = apply_instant_deload(schedule, today.weekday(), params.percentage)
        elif reply.action == "adjust_exercise":
            edit_params = params.exercise_edit
            if edit_params is None:
                return {"applied": False, "action": None, "reply": "Capy chưa rõ bài tập hoặc mức chỉnh bạn muốn. Bạn nói cụ thể hơn giúp Capy nhé. 🦫✨"}
            raw_profile = load_profile(email)
            equipment, limits = _safe_filters_for_capybara(raw_profile)
            max_diff = raw_profile.get("fitness_level") if isinstance(raw_profile, dict) else None
            muscle_map = {
                "legs": {"quads", "hamstrings", "calves", "glutes", "hip_flexors"},
                "chest": {"chest"},
                "back": {"back"},
                "shoulders": {"shoulders"},
                "arms": {"biceps", "triceps"},
                "core": {"core"},
            }
            updated, changes = adjust_schedule_exercises(
                schedule,
                edit_params.mode,
                planner.get_catalog(),
                today.weekday(),
                equipment,
                limits,
                target_day=edit_params.target_day,
                exercise_id=edit_params.exercise_id,
                muscle_groups=muscle_map.get(edit_params.muscle_group or ""),
                target_reps=edit_params.target_reps,
                overload_pct=edit_params.overload_pct,
                max_difficulty=max_diff,
            )
            if not changes:
                return {
                    "applied": False,
                    "action": None,
                    "reply": "Từ hôm nay đến cuối tuần chưa tìm thấy bài tập phù hợp để chỉnh theo yêu cầu này. Bạn có thể kiểm tra lại ở mục Kế hoạch nhé. 🦫✨",
                }
            summary = "Capy đã chuẩn bị bản xem trước chỉnh bài tập theo yêu cầu. Bạn kiểm tra rồi bấm Áp dụng nhé."
        elif reply.action == "update_profile":
            raw_profile = load_profile(email)
            if not isinstance(raw_profile, dict) or not any(
                k in raw_profile for k in ("restrictions", "email", "fitness_level")
            ):
                raw_profile = _default_profile_for_capybara(email)
            patch_dict = params.profile_patch.model_dump(exclude_none=True) if params.profile_patch else {}
            cand_profile, profile_changes, val_errors = apply_profile_patch(raw_profile, patch_dict)
            if val_errors:
                return {"applied": False, "action": None, "reply": f"{' '.join(val_errors)} Bạn kiểm tra lại giúp Capy nhé. 🦫✨"}
            if not profile_changes:
                unsupported = extract_unsupported_equipment(raw_message)
                if unsupported:
                    return {
                        "applied": False,
                        "action": None,
                        "reply": (
                            f"Hệ thống hiện chưa có bài tập dùng {', '.join(unsupported)} — "
                            "các thông tin hợp lệ khác (nếu có) hiện đã có sẵn trong Hồ sơ rồi nhé. 🦫✨"
                        ),
                    }
                return {"applied": False, "action": None, "reply": "Hồ sơ của bạn hiện đã có sẵn các thông tin này rồi nên chưa cần thay đổi gì thêm nhé. 🦫✨"}
            affects_schedule = any(
                cand_profile.get(k) != raw_profile.get(k)
                for k in ("equipment", "restrictions", "days_per_week", "fitness_level")
            )
            if affects_schedule:
                updated, realign_changes = planner.compute_profile_realignment(
                    schedule, cand_profile, catalog=planner.get_catalog(), today=today,
                )
            else:
                updated, realign_changes = deepcopy(schedule), []
            changes = []
            profile_original = deepcopy(raw_profile)
            profile_updated = cand_profile
            profile_change_label = "; ".join(profile_changes)
            preview_title = "Xem trước cập nhật Hồ sơ & Lịch tập" if realign_changes else "Xem trước cập nhật Hồ sơ"
            summary = (
                "Capy đã chuẩn bị bản xem trước cập nhật Hồ sơ và đồng bộ lại lịch tập cho bạn. Bạn xem rồi bấm Áp dụng nhé."
                if realign_changes
                else "Capy đã chuẩn bị bản xem trước cập nhật Hồ sơ cho bạn. Bạn xem rồi bấm Áp dụng nhé."
            )
            unsupported = extract_unsupported_equipment(raw_message)
            if unsupported:
                summary += f" (Lưu ý: hệ thống chưa có bài cho {', '.join(unsupported)} nên Capy chỉ đưa phần hợp lệ vào bản xem trước.)"
        else:
            return {}

        if reply.skill == "rest_days":
            _remember(_REST_CONTEXT, token, (monotonic() + _DRAFT_TTL, params))
        else:
            _REST_CONTEXT.pop(token, None)
        _MOVE_CONTEXT.pop(token, None)
        if not changes and profile_updated is None:
            if reply.skill in {"shoulder_today", "legs_today"}:
                return {"applied": False, "reply": f"{summary} 🦫✨"}
            if reply.action == "apply_instant_deload":
                today_day = schedule[today.weekday()]
                if today_day.get("is_rest"):
                    return {"applied": False, "reply": "Hôm nay là ngày nghỉ theo lịch, nên chưa có buổi tập để giảm tải. 🦫✨"}
                if today_day.get("is_completed") or today_day.get("workout_status") in {"completed", "in_progress"}:
                    return {"applied": False, "reply": "Buổi tập hôm nay đã bắt đầu hoặc hoàn thành nên Capy giữ nguyên. Bạn có thể chọn ngày mai hoặc chỉnh trực tiếp ở mục Kế hoạch nhé. 🦫✨"}
                if today_day.get("instant_deload_applied"):
                    return {"applied": False, "reply": "Buổi hôm nay đã được giảm tải trước đó rồi nên Capy giữ nguyên để tránh giảm quá sâu. 🦫✨"}
            if reply.action == "swap_exercise_for_injury" and params.joint:
                joint_label = PAIN_REGION_LABELS.get(params.joint, params.joint).lower()
                equipment, limits = _safe_filters_for_capybara(load_profile(email))
                combined_limits = set(limits) | ({params.joint} if params.joint in INJURIES else set())
                pain_muscles = FALLBACK_PAIN_MUSCLES.get(params.joint, frozenset())
                safe_names = [
                    ex["name"]
                    for ex in planner.get_catalog()
                    if combined_limits.isdisjoint(ex.get("avoid_if", []))
                    and pain_muscles.isdisjoint(ex.get("primary_muscles", []))
                    and set(ex.get("equipment", [])).issubset(equipment)
                ][:3]
                suggestion = f" Nếu muốn tập thêm bài nhẹ an toàn cho {joint_label}, bạn có thể thử: {', '.join(safe_names)}." if safe_names else ""
                return {
                    "applied": False,
                    "reply": f"Từ hôm nay đến cuối tuần chưa có bài nào trong lịch gây áp lực lên {joint_label}, nên lịch hiện tại đã an toàn.{suggestion} 🦫✨",
                }
            return {"applied": False, "reply": "Lịch hiện tại đã phù hợp hoặc không có buổi nào cần đổi. 🦫✨"}

        draft = PlanDraft(
            token_urlsafe(24), monotonic() + _DRAFT_TTL, today, next_week,
            deepcopy(schedule), updated, changes, reply.action, params,
            skill=reply.skill,
            profile_original=profile_original,
            profile_updated=profile_updated,
            profile_change_label=profile_change_label,
            profile_changes=profile_changes,
            realign_changes=realign_changes,
            preview_title=preview_title,
        )
        _remember(_PENDING_PLANS, token, draft)
    return {
        "applied": False,
        "diff": {"changes": changes},
        "preview": _describe_preview(draft),
        "reply": f"{summary} 🦫✨",
    }


def _save_chat_reply(email, message, result):
    persisted = False
    persistence_error = None
    if email:
        try:
            append_chat_exchange(email, message, result)
            persisted = True
        except OSError:
            logger.exception("Failed to persist Capybara chat exchange for user %s", user_history_key(email)[:16])
            persistence_error = "Không thể lưu lịch sử trò chuyện lên máy chủ. Dữ liệu mới chỉ còn trên trình duyệt."
    return CapybaraChatResponse(**result, persisted=persisted, persistence_error=persistence_error)


_CHAT_MEMORY_RECENT_TURNS = 20
_CHAT_MEMORY_TURN_MAX_CHARS = 800
_CHAT_MEMORY_EARLIER_USER_NOTES = 15
_CHAT_MEMORY_NOTE_MAX_CHARS = 180


def _build_chat_memory(email: str) -> tuple[list[dict[str, str]], list[str]]:
    """Return (recent multi-turn history, compact notes from earlier user turns) for chat memory."""
    try:
        history = load_chat_history(email)
    except Exception:
        return [], []
    if not history:
        return [], []

    cleaned: list[dict[str, str]] = []
    for item in history:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role", "")).strip().lower()
        if role not in {"user", "assistant"}:
            continue
        content = str(item.get("content") or item.get("text") or "").strip()
        if not content:
            continue
        if role == "assistant" and isinstance(item.get("diff"), dict):
            raw_changes = item["diff"].get("changes")
            if isinstance(raw_changes, list) and raw_changes:
                try:
                    preview_lines = [_describe_change(ch) for ch in raw_changes[:7]]
                    content = f"{content}\n[Đề xuất thay đổi trước đó: {'; '.join(preview_lines)}]"
                except Exception:
                    pass
        cleaned.append({"role": role, "content": content[:_CHAT_MEMORY_TURN_MAX_CHARS]})

    recent = cleaned[-_CHAT_MEMORY_RECENT_TURNS:]
    earlier_slice = cleaned[:-_CHAT_MEMORY_RECENT_TURNS]
    earlier_notes = [
        turn["content"][:_CHAT_MEMORY_NOTE_MAX_CHARS]
        for turn in earlier_slice
        if turn["role"] == "user" and turn["content"] not in {"Áp dụng đề xuất", "Bỏ qua đề xuất"}
    ][-_CHAT_MEMORY_EARLIER_USER_NOTES:]
    return recent, earlier_notes


def _build_chat_user_context(
    email: str,
    today: date,
    earlier_chat_notes: list[str] | None = None,
    *,
    include_recent_summary: bool = True,
) -> str:
    parts: list[str] = []
    try:
        profile = load_profile(email) or {}
    except Exception:
        profile = {}
    if profile:
        name = profile.get("name") or "Chưa đặt"
        weight = profile.get("weight_kg")
        height = profile.get("height_cm")
        age = profile.get("age")
        days_pw = profile.get("days_per_week") or 4
        dur = profile.get("session_duration_minutes") or 45
        goal = profile.get("goal") or "Chưa đặt"
        level = profile.get("fitness_level") or "Chưa đặt"
        limits = ", ".join(profile.get("restrictions") or []) or "Không"
        equip = ", ".join(profile.get("equipment") or []) or "Chỉ Bodyweight"
        bmi_label = "Chưa tính"
        try:
            if float(weight or 0) > 0 and float(height or 0) > 0:
                bmi_val = float(weight) / ((float(height) / 100.0) ** 2)
                bmi_label = f"{bmi_val:.1f}"
        except (TypeError, ValueError, ZeroDivisionError):
            bmi_label = "Chưa tính"
        parts.append(
            f"Hồ sơ: Tên={name}; Cân nặng={weight}kg; Chiều cao={height}cm; BMI={bmi_label}; Tuổi={age}; "
            f"Mục tiêu={goal}; Trình độ={level}; {days_pw} buổi/tuần ({dur} phút/buổi); "
            f"Hạn chế={limits}; Dụng cụ={equip}."
        )
    try:
        schedule = planner.get_user_schedule(email)
        week = []
        for index, day in enumerate(schedule):
            label = f"{day['day']} (hôm nay)" if index == today.weekday() else day["day"]
            status = " (đã hoàn thành)" if day.get("is_completed") or day.get("workout_status") == "completed" else ""
            ex_parts = []
            for ex in day.get("exercises", []):
                ex_name = ex.get("name") or ex.get("id") or "Bài tập"
                sets_v = ex.get("sets")
                reps_v = ex.get("reps")
                vol = f" ({sets_v}x{reps_v})" if sets_v and reps_v else ""
                paused_tag = " [tạm ngừng]" if ex.get("paused") else ""
                ex_parts.append(f"{ex_name}{vol}{paused_tag}")
            exercises = ", ".join(ex_parts)
            agenda = "Nghỉ" if day.get("is_rest") else (exercises or "Chưa có bài")
            week.append(f"{label}{status}: {agenda}")
        parts.append("Lịch tuần này: " + " | ".join(week))
    except Exception:
        pass
    try:
        workouts, evaluations = progress.read_progress_snapshot(email)
        streak_info = compute_streak(workouts or [], reference_date=today)
        recent_w = [
            f"{w.get('actual_date') or str(w.get('completed_at') or '')[:10]} ({w.get('day') or ''}): "
            f"{w.get('exercise_name') or w.get('exercise_id') or 'Buổi tập'} ({w.get('reps', 0)} reps, {w.get('status', 'completed')})"
            for w in (workouts or [])[-5:]
            if isinstance(w, dict)
        ]
        recovery_rows = compute_muscle_recovery(
            workouts or [],
            evaluations or [],
            catalog=planner.get_catalog(),
            now=datetime.combine(today, datetime.now().time()),
            restrictions=profile.get("restrictions") if isinstance(profile, dict) else None,
        )
        injured_muscles = [
            f"{row.get('short_name') or row.get('muscle_key')} (chấn thương - đang bảo vệ)"
            for row in (recovery_rows or [])
            if isinstance(row, dict) and (row.get("is_injured") or row.get("tier") == "injured")
        ]
        fatigued = [
            f"{row.get('short_name') or row.get('muscle_key')} ({str(row.get('countdown_text') or '').lower()})"
            for row in (recovery_rows or [])
            if isinstance(row, dict)
            and not (row.get("is_injured") or row.get("tier") == "injured")
            and (row.get("remaining_seconds") or 0) > 0
        ]
        injured_clause = f" Cơ đang bảo vệ do chấn thương: {', '.join(injured_muscles)};" if injured_muscles else ""
        parts.append(
            f"Tiến độ & Phục hồi: Chuỗi {streak_info.get('current_streak_days', 0)} ngày; "
            f"Lịch sử gần nhất: {('; '.join(recent_w) if recent_w else 'Chưa có buổi tập nào được ghi nhận')};"
            f"{injured_clause} "
            f"Cơ đang hồi phục: {(', '.join(fatigued) if fatigued else 'Các nhóm cơ còn lại đều sẵn sàng')}."
        )
    except Exception:
        logger.debug("Could not append progress/recovery context", exc_info=True)
    if include_recent_summary:
        try:
            recent = load_chat_history(email)[-6:]
            convo = [
                f"{item.get('role')}: {str(item.get('content') or item.get('text') or '')[:140]}"
                for item in recent
                if item.get("content") or item.get("text")
            ]
            if convo:
                parts.append("Hội thoại gần đây: " + " | ".join(convo))
        except Exception:
            pass
    if earlier_chat_notes:
        parts.append(
            "Chi tiết người dùng đã chia sẻ sớm hơn trong đoạn chat: "
            + " | ".join(earlier_chat_notes)
        )
    return "\n".join(parts)


@router.post("/chat", response_model=CapybaraChatResponse)
def chat_with_capybara(
    payload: CapybaraChatRequest,
    request: Request,
    x_fitsense_user: Annotated[str | None, Header(alias="X-FitSense-User")] = None,
) -> CapybaraChatResponse:
    email = _resolve_client_user(request, expected_user=x_fitsense_user)
    _, token = resolve_authenticated_session(request)
    today = date.today()
    now = monotonic()
    with weekly_action_storage.PLAN_LOCK:
        displayed_draft = _PENDING_PLANS.get(token)
        pending_rest = _REST_CONTEXT.get(token)
        if pending_rest and pending_rest[0] <= now:
            _REST_CONTEXT.pop(token, None)
            pending_rest = None
        pending_move = _MOVE_CONTEXT.get(token)
        if pending_move and pending_move[0] <= now:
            _MOVE_CONTEXT.pop(token, None)
            pending_move = None
    chat_history, earlier_notes = _build_chat_memory(email) if email else ([], [])
    user_context = (
        _build_chat_user_context(email, today, earlier_notes, include_recent_summary=False)
        if email
        else None
    )
    extra_kwargs: dict[str, Any] = {}
    if user_context:
        extra_kwargs["user_context"] = user_context
    if chat_history:
        extra_kwargs["chat_history"] = chat_history
    if pending_rest:
        extra_kwargs["rest_context"] = pending_rest[1]
    elif pending_move:
        extra_kwargs["move_context"] = pending_move[1]
    try:
        reply = respond_to_message(payload.message, today=today, **extra_kwargs)
    except LocalAIServiceError as exc:
        raise HTTPException(503, str(exc)) from exc
    result = reply.model_dump()
    if requests_preview_confirmation(payload.message):
        with weekly_action_storage.PLAN_LOCK:
            current = _PENDING_PLANS.get(token)
            if current and current is displayed_draft and current.issued_date == today and current.expires_at > monotonic():
                result.update(applied=False, preview=_describe_preview(current))
            else:
                result["reply"] = "Chưa có bản xem trước còn hiệu lực. Bạn có thể yêu cầu Capy tạo lại đề xuất. 🦫✨"
        return _save_chat_reply(email, payload.message, result)
    with weekly_action_storage.PLAN_LOCK:
        _PENDING_PLANS.pop(token, None)
        if reply.skill != "rest_days":
            _REST_CONTEXT.pop(token, None)
    try:
        schedule_day = requested_schedule_day(payload.message, today)
    except ValueError as exc:
        with weekly_action_storage.PLAN_LOCK:
            _MOVE_CONTEXT.pop(token, None)
        result.update(intent="QA_FITNESS_APP", action=None, skill=None, params=IntentParams(), reply=f"{exc} 🦫✨")
        return _save_chat_reply(email, payload.message, result)
    if schedule_day and not (reply.action or reply.skill):
        with weekly_action_storage.PLAN_LOCK:
            _MOVE_CONTEXT.pop(token, None)
        if email is None:
            result["reply"] = "Bạn đăng nhập để Capy xem lịch tập nhé. 🦫✨"
        else:
            week_offset = (_monday(schedule_day) - _monday(today)).days
            if week_offset not in (0, 7):
                result["reply"] = "Capy có thể xem lịch tuần này và tuần sau. Bạn mở mục Kế hoạch để xem thêm nhé. 🦫✨"
            else:
                try:
                    week = _target_schedule(email, today, next_week=week_offset == 7)
                    day = week[schedule_day.weekday()]
                    label = "tuần này" if not week_offset else f"tuần sau ({schedule_day:%d/%m/%Y})"
                    result["reply"] = f"{day['day']} {label}: {_describe_day(day)}. 🦫✨"
                except (OSError, ValueError, HTTPException, IndexError):
                    logger.exception("Could not read schedule for %s", user_history_key(email)[:16])
                    result["reply"] = "Capy chưa đọc được lịch tập. Bạn thử lại nhé. 🦫✨"
            result["intent"] = "QA_FITNESS_APP"
    elif reply.action or reply.skill:
        if email is None:
            message = "Bạn đăng nhập để Capy cập nhật lịch tập nhé." if reply.action else "Bạn đăng nhập để Capy xem lịch tập nhé."
            result.update(applied=False, reply=f"{message} 🦫✨")
        else:
            try:
                if reply.skill == "workout_brief":
                    _MOVE_CONTEXT.pop(token, None)
                    workouts, evaluations = progress.read_progress_snapshot(email)
                    schedule = deepcopy(planner.get_user_schedule(email))
                    raw_profile = load_profile(email) or {}
                    text = workout_brief(
                        schedule,
                        workouts,
                        evaluations,
                        planner.get_catalog(),
                        today,
                        restrictions=raw_profile.get("restrictions") if isinstance(raw_profile, dict) else None,
                    )
                    result["reply"] = f"{text} 🦫✨"
                elif reply.skill == "weekly_review":
                    _MOVE_CONTEXT.pop(token, None)
                    workouts, _ = progress.read_progress_snapshot(email)
                    schedule = deepcopy(planner.get_user_schedule(email))
                    result["reply"] = f"{weekly_review(schedule, workouts, today)} 🦫✨"
                else:
                    result.update(_preview_chat_action(email, token, reply, today, raw_message=payload.message))
            except (ActionError, WorkoutPlanError) as exc:
                result.update(applied=False, reply=f"{exc} 🦫✨")
            except (OSError, ValueError, HTTPException):
                logger.exception("Could not prepare Capybara plan for %s", user_history_key(email)[:16])
                result.update(applied=False, reply="Capy chưa đọc được lịch tập. Bạn thử lại nhé. 🦫✨")
    else:
        with weekly_action_storage.PLAN_LOCK:
            if reply.intent == "RESCHEDULE_DELOAD" and (
                reply.params.from_day is not None
                or reply.params.to_day is not None
                or reply.reply.startswith("Bạn muốn dời buổi tập từ ngày nào")
            ):
                _remember(_MOVE_CONTEXT, token, (monotonic() + _DRAFT_TTL, reply.params))
            else:
                _MOVE_CONTEXT.pop(token, None)
    return _save_chat_reply(email, payload.message, result)


@router.post("/chat/confirm", response_model=CapybaraChatResponse)
def confirm_chat_plan(
    payload: PlanDecision,
    request: Request,
    x_fitsense_user: Annotated[str | None, Header(alias="X-FitSense-User")] = None,
) -> CapybaraChatResponse:
    email = _resolve_client_user(request, expected_user=x_fitsense_user, require_auth=True)
    _, token = resolve_authenticated_session(request)
    today = date.today()
    with weekly_action_storage.PLAN_LOCK:
        draft = _PENDING_PLANS.get(token)
        if not draft or draft.id != payload.draft_id:
            raise HTTPException(409, "Bản xem trước đã hết hiệu lực. Hãy yêu cầu Capy tạo lại.")
        if draft.expires_at <= monotonic() or draft.issued_date != today:
            _PENDING_PLANS.pop(token, None)
            raise HTTPException(409, "Bản xem trước đã hết hiệu lực. Hãy yêu cầu Capy tạo lại.")
        if not payload.apply:
            _PENDING_PLANS.pop(token, None)
            _REST_CONTEXT.pop(token, None)
            _MOVE_CONTEXT.pop(token, None)
            result = {"intent": "RESCHEDULE_DELOAD", "applied": False, "reply": "Capy đã bỏ bản xem trước. 🦫✨"}
            return _save_chat_reply(email, "Bỏ qua đề xuất", result)
        has_schedule_changes = bool(draft.changes) or bool(draft.realign_changes)
        try:
            target_date = _monday(today) + timedelta(days=7) if draft.next_week else today
            if draft.action == "update_profile" and draft.profile_original is not None:
                current_disk_profile = load_profile(email)
                if current_disk_profile is not None and current_disk_profile != draft.profile_original:
                    _PENDING_PLANS.pop(token, None)
                    raise HTTPException(409, "Hồ sơ đã thay đổi từ khi xem trước. Hãy yêu cầu Capy tạo lại.")
            if has_schedule_changes:
                if _target_schedule(email, today, draft.next_week) != draft.original:
                    _PENDING_PLANS.pop(token, None)
                    raise HTTPException(409, "Lịch đã thay đổi từ khi xem trước. Hãy yêu cầu Capy tạo lại.")
                weekly_action_storage.save_plan(email, draft.updated, target_date)
            if draft.profile_updated is not None:
                save_profile(email, draft.profile_updated)
                if email != "guest" and draft.profile_updated.get("name") and (
                    draft.profile_updated.get("name") != (draft.profile_original or {}).get("name")
                ):
                    sync_user_display_name(email, draft.profile_updated["name"])
        except (OSError, ValueError) as exc:
            logger.exception("Could not save Capybara plan for %s", user_history_key(email)[:16])
            raise HTTPException(503, "Capy chưa lưu được lịch. Bạn có thể thử Áp dụng lại.") from exc
        if has_schedule_changes:
            if not draft.next_week:
                planner.USER_SCHEDULES[email] = draft.updated
                progress.clear_auto_applied_baselines(email)
            else:
                current_week = (
                    weekly_action_storage.read_latest_week_number(email, today)
                    or planner.USER_WEEK_NUMBERS.get(email, 1)
                )
                weekly_action_storage.save_week_number(email, current_week + 1, target_date)
        _PENDING_PLANS.pop(token, None)
        _REST_CONTEXT.pop(token, None)
        _MOVE_CONTEXT.pop(token, None)

    visible = next((change for change in draft.changes if change.get("status") != "paused"), None)
    paused_changes = [change for change in draft.changes if change.get("status") == "paused"]
    details = None
    if draft.action == "update_profile":
        change_items = draft.profile_changes or ([draft.profile_change_label] if draft.profile_change_label else [])
        if len(change_items) == 1 and " → " in change_items[0]:
            field_part, transition = change_items[0].split(": ", 1) if ": " in change_items[0] else ("", change_items[0])
            old_part, new_part = transition.split(" → ", 1)
            old_label = f"{field_part}: {old_part}" if field_part else old_part
            new_label = f"{field_part}: {new_part}" if field_part else new_part
        else:
            old_label = f"{len(change_items)} mục Hồ sơ cũ"
            new_label = f"Đã cập nhật {len(change_items)} mục"
        note_text = " · ".join(change_items)
        if draft.realign_changes:
            note_text = f"{note_text} · Đồng bộ {len(draft.realign_changes)} thay đổi lịch tuần"
        details = {
            "target_day": "Hồ sơ thể chất",
            "old_label": old_label,
            "new_label": new_label,
            "note": note_text,
            "navigate_target": "profile",
        }
    elif visible and draft.skill == "rest_days":
        old_active = sum(not d.get("is_rest") for d in draft.original)
        new_active = sum(not d.get("is_rest") for d in draft.updated)
        active_names = [d["day"] for d in draft.updated if not d.get("is_rest")]
        details = {
            "target_day": ", ".join(active_names) or "Tuần nghỉ phục hồi",
            "old_label": f"{old_active} buổi/tuần",
            "new_label": f"{new_active} buổi/tuần",
            "note": draft.profile_change_label or f"Đã cập nhật lịch ({new_active} buổi tập, {7 - new_active} ngày nghỉ).",
        }
    elif visible:
        details = {"target_day": draft.params.to_day or visible["target_day"]}
        old_ex_obj = visible.get("old_exercise") if isinstance(visible.get("old_exercise"), dict) else {}
        new_ex_obj = visible.get("new_exercise") if isinstance(visible.get("new_exercise"), dict) else {}
        old_name = old_ex_obj.get("name") or old_ex_obj.get("id") or "Bài tập"
        if visible.get("status") in {"replaced", "restored"}:
            details.update(
                old_exercise=old_name,
                new_exercise=new_ex_obj.get("name") or new_ex_obj.get("id") or "Bài tập",
            )
        elif visible.get("status") == "removed":
            details.update(
                old_exercise=old_name,
                new_exercise="Đã bỏ khỏi buổi tập",
                note=f"Đã bỏ {old_name} ở {visible['target_day']} theo yêu cầu.",
            )
        elif visible.get("status") == "adjusted":
            details.update(
                old_exercise=f"{old_name} ({old_ex_obj.get('reps')} reps)",
                new_exercise=f"{old_name} ({new_ex_obj.get('reps')} reps)",
                note=f"Đã điều chỉnh số rep của {old_name} trên {visible['target_day']}.",
            )
        if draft.profile_change_label:
            details["note"] = draft.profile_change_label
    elif paused_changes:
        first_old = paused_changes[0]["old_exercise"].get("name") or paused_changes[0]["old_exercise"].get("id") or "Bài tập"
        extra = f" (+{len(paused_changes) - 1} bài khác)" if len(paused_changes) > 1 else ""
        days_list = list(dict.fromkeys(c["target_day"] for c in paused_changes))
        details = {
            "status": "paused",
            "target_day": ", ".join(days_list),
            "old_exercise": f"{first_old}{extra}",
            "new_exercise": "Tạm ngừng (chưa có bài thay thế an toàn)",
            "note": draft.profile_change_label or f"Đã tạm ngừng {len(paused_changes)} bài để bảo vệ vùng đang đau.",
        }
    elif draft.profile_change_label:
        if draft.skill == "rest_days":
            details = {
                "target_day": "Hồ sơ thể chất",
                "old_label": f"{(draft.profile_original or {}).get('days_per_week', '?')} buổi/tuần",
                "new_label": f"{(draft.profile_updated or {}).get('days_per_week', '?')} buổi/tuần",
                "note": draft.profile_change_label,
            }
        else:
            label = INJURIES.get(draft.params.joint or "", draft.params.joint or "chấn thương")
            if draft.action == "remove_injury_restriction":
                details = {
                    "target_day": "Hồ sơ thể chất",
                    "old_exercise": f"Hạn chế: {label}",
                    "new_exercise": "Đã gỡ hạn chế (An toàn)",
                    "note": draft.profile_change_label,
                }
            else:
                details = {
                    "target_day": "Hồ sơ thể chất",
                    "old_exercise": "Chưa ghi nhận hạn chế",
                    "new_exercise": f"Hạn chế: {label}",
                    "note": draft.profile_change_label,
                }
    if draft.action == "update_profile":
        if has_schedule_changes:
            message = "Capy đã cập nhật Hồ sơ thể chất và đồng bộ lại lịch tập cho bạn."
        else:
            message = "Capy đã lưu cập nhật Hồ sơ thể chất cho bạn."
    elif draft.action == "remove_injury_restriction":
        if draft.profile_updated is not None and has_schedule_changes:
            message = "Capy đã gỡ hạn chế khỏi Hồ sơ và khôi phục các bài tập phù hợp."
        else:
            message = "Capy đã gỡ hạn chế khỏi Hồ sơ thể chất của bạn."
    elif draft.skill == "rest_days":
        if draft.profile_updated is not None and has_schedule_changes:
            message = "Capy đã cập nhật lịch tập và đồng bộ mục tiêu số ngày/tuần vào Hồ sơ."
        elif draft.profile_updated is not None:
            message = "Capy đã đồng bộ mục tiêu số ngày tập/tuần vào Hồ sơ."
        else:
            message = "Capy đã lưu lịch cho tuần sau." if draft.next_week else "Capy đã cập nhật lịch tập."
    elif draft.profile_updated is not None and has_schedule_changes:
        message = "Capy đã thêm hạn chế vào Hồ sơ và cập nhật bài tập an toàn."
    elif draft.profile_updated is not None:
        message = "Capy đã lưu hạn chế vào Hồ sơ để bảo vệ các tuần tập tiếp theo."
    else:
        message = "Capy đã lưu lịch cho tuần sau." if draft.next_week else "Capy đã cập nhật lịch tập."
    resolved_intent = (
        "INJURY_REPORT" if draft.action in {"swap_exercise_for_injury", "remove_injury_restriction"}
        else "RESCHEDULE_DELOAD"
    )
    return _save_chat_reply(email, "Áp dụng đề xuất", {
        "intent": resolved_intent, "applied": True, "diff": {"changes": draft.changes},
        "action": draft.action, "skill": draft.skill, "params": draft.params, "action_result": details,
        "reply": f"{message} 🦫✨",
    })


@router.get("/history")
def get_capybara_history(
    request: Request,
    x_fitsense_user: Annotated[str | None, Header(alias="X-FitSense-User")] = None,
) -> dict[str, Any]:
    email = _resolve_client_user(request, expected_user=x_fitsense_user, require_auth=False)
    if not email:
        return {
            "authenticated": False,
            "user_key": None,
            "messages": [],
        }
    try:
        messages = load_chat_history(email)
    except OSError as exc:
        logger.exception(
            "Failed to load Capybara chat history for user %s",
            user_history_key(email)[:16],
        )
        raise HTTPException(
            status_code=500,
            detail="Không thể đọc lịch sử trò chuyện từ máy chủ. Đang hiển thị bản lưu cục bộ (nếu có).",
        ) from exc

    return {
        "authenticated": True,
        "user_key": user_history_key(email)[:16],
        "messages": messages,
    }


@router.post("/history")
def save_capybara_history(
    payload: CapybaraHistorySaveRequest,
    request: Request,
    x_fitsense_user: Annotated[str | None, Header(alias="X-FitSense-User")] = None,
) -> dict[str, Any]:
    email = _resolve_client_user(request, expected_user=x_fitsense_user, require_auth=True)
    try:
        saved = save_chat_history(email, payload.messages)
    except OSError as exc:
        logger.exception(
            "Failed to save Capybara chat history for user %s",
            user_history_key(email)[:16],
        )
        raise HTTPException(
            status_code=500,
            detail="Không thể lưu lịch sử trò chuyện lên máy chủ. Dữ liệu hiện chỉ được lưu cục bộ.",
        ) from exc

    return {
        "success": True,
        "user_key": user_history_key(email)[:16],
        "count": len(saved),
        "messages": saved,
    }


@router.delete("/history")
def delete_capybara_history(
    request: Request,
    x_fitsense_user: Annotated[str | None, Header(alias="X-FitSense-User")] = None,
) -> dict[str, Any]:
    email = _resolve_client_user(request, expected_user=x_fitsense_user, require_auth=True)
    _, token = resolve_authenticated_session(request)
    with weekly_action_storage.PLAN_LOCK:
        _PENDING_PLANS.pop(token, None)
        _REST_CONTEXT.pop(token, None)
        _MOVE_CONTEXT.pop(token, None)
    try:
        cleared = clear_chat_history(email)
    except OSError as exc:
        logger.exception(
            "Failed to delete Capybara chat history for user %s",
            user_history_key(email)[:16],
        )
        raise HTTPException(
            status_code=500,
            detail="Không thể xóa lịch sử trò chuyện trên máy chủ. Dữ liệu mới được xóa cục bộ.",
        ) from exc

    return {
        "success": True,
        "authenticated": True,
        "cleared": cleared,
    }
