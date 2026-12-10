"""Capybara Workout Mascot Companion Router."""

import logging
import random
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, timedelta
from secrets import token_urlsafe
from time import monotonic
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field, StringConstraints, computed_field

from backend import weekly_action_storage
from backend.routers import planner, progress
from backend.routers.auth import resolve_authenticated_session
from src.capybara_actions import ActionError, apply_instant_deload, move_workout_day, swap_exercise_for_injury
from src.adaptive_weekly_plan import generate_next_week_schedule
from src.capybara_agent import Action, CapybaraReply, IntentParams, respond_to_message
from src.capybara_coaching import review_shoulder_workout, schedule_rest_days, weekly_review, workout_brief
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
from src.planner_generation import planner_profile_filters
from src.profile import load_profile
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


@router.get("/status")
def get_capybara_status(request: Request = None):
    with progress._PROGRESS_LOCK:
        if request is not None:
            progress.sync_user_progress_for_request(request)
        worked_out = compute_streak(list(progress.WORKOUT_HISTORY))["has_worked_out_today"]
    quotes = QUOTES_DONE if worked_out else QUOTES_PENDING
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
        return self.action is not None or self.preview is not None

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


class PlanDecision(BaseModel):
    draft_id: Annotated[str, StringConstraints(min_length=20, max_length=64)]
    apply: bool


_PENDING_PLANS: dict[str, PlanDraft] = {}
_REST_CONTEXT: dict[str, tuple[float, IntentParams]] = {}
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
        label = "Bỏ khỏi buổi hôm nay" if change.get("status") == "skip_today" else "Tạm ngừng"
        return f"{name}: {original} → {label}"
    replacement = new.get("name") or new.get("id") or original
    if change.get("status") == "replaced":
        return f"{name}: {original} → {replacement}"
    return f"{name}: {original}, {old.get('reps')} → {new.get('reps')} rep"


def _preview_chat_action(email, token, reply, today):
    params = reply.params
    summary = "Capy đã chuẩn bị thay đổi. Bạn xem trước rồi chọn Áp dụng nhé."
    next_week = False
    if reply.skill == "rest_days":
        if params.rest_days is None or params.week is None or (params.rest_days == 1 and not params.rest_day):
            with weekly_action_storage.PLAN_LOCK:
                _remember(_REST_CONTEXT, token, (monotonic() + _DRAFT_TTL, params))
            if params.rest_days is None:
                return {"reply": "Bạn muốn nghỉ bao nhiêu ngày mỗi tuần? 🦫✨"}
            if params.week is None:
                question = f"Bạn muốn nghỉ {params.rest_days} ngày. Áp dụng tuần này hay tuần sau?"
                if params.rest_days == 1 and not params.rest_day:
                    question += " Bạn muốn giữ ngày nào để nghỉ?"
                return {"reply": f"{question} 🦫✨"}
            return {"reply": "Bạn muốn giữ ngày nào để nghỉ? 🦫✨"}
        next_week = params.week == "next"

    with weekly_action_storage.PLAN_LOCK:
        schedule = _target_schedule(email, today, next_week)
        if reply.skill == "shoulder_today":
            updated, changes, summary = review_shoulder_workout(schedule, planner.get_catalog(), today)
        elif reply.skill == "rest_days":
            monday = _monday(today) + (timedelta(days=7) if next_week else timedelta())
            history, _ = progress.read_progress_snapshot(email)
            updated, changes = schedule_rest_days(
                schedule, params.rest_days, params.rest_day, 0 if next_week else today.weekday(), monday, history,
            )
            week_label = "Tuần sau" if next_week else "Tuần này"
            summary = f"{week_label} ({monday:%d/%m}) sẽ có {params.rest_days} ngày nghỉ. Bạn xem các buổi thay đổi bên dưới nhé."
        elif reply.action == "swap_exercise_for_injury":
            equipment, limits = planner_profile_filters(load_profile(email) or {})
            updated, changes = swap_exercise_for_injury(
                schedule, params.joint, planner.get_catalog(), today.weekday(), equipment, limits,
            )
        elif reply.action == "move_workout_day":
            updated, changes = move_workout_day(schedule, params.from_day, params.to_day)
        elif reply.action == "apply_instant_deload":
            updated, changes = apply_instant_deload(schedule, today.weekday(), params.percentage)
        else:
            return {}

        if reply.skill == "rest_days":
            _remember(_REST_CONTEXT, token, (monotonic() + _DRAFT_TTL, params))
        else:
            _REST_CONTEXT.pop(token, None)
        if not changes:
            if reply.skill == "shoulder_today":
                return {"applied": False, "reply": f"{summary} 🦫✨"}
            return {"applied": False, "reply": "Lịch hiện tại đã phù hợp hoặc không có buổi nào cần đổi. 🦫✨"}

        draft = PlanDraft(
            token_urlsafe(24), monotonic() + _DRAFT_TTL, today, next_week,
            deepcopy(schedule), updated, changes, reply.action, params,
        )
        _remember(_PENDING_PLANS, token, draft)
    return {
        "applied": False,
        "diff": {"changes": changes},
        "preview": {"id": draft.id, "changes": [_describe_change(change) for change in changes]},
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


@router.post("/chat", response_model=CapybaraChatResponse)
def chat_with_capybara(
    payload: CapybaraChatRequest,
    request: Request,
    x_fitsense_user: Annotated[str | None, Header(alias="X-FitSense-User")] = None,
) -> CapybaraChatResponse:
    email = _resolve_client_user(request, expected_user=x_fitsense_user)
    _, token = resolve_authenticated_session(request)
    today = date.today()
    with weekly_action_storage.PLAN_LOCK:
        _PENDING_PLANS.pop(token, None)
        pending = _REST_CONTEXT.get(token)
        if pending and pending[0] <= monotonic():
            _REST_CONTEXT.pop(token, None)
            pending = None
    if pending:
        reply = respond_to_message(payload.message, today=today, rest_context=pending[1])
    else:
        reply = respond_to_message(payload.message, today=today)
    result = reply.model_dump()
    if reply.action or reply.skill:
        if email is None:
            message = "Bạn đăng nhập để Capy cập nhật lịch tập nhé." if reply.action else "Bạn đăng nhập để Capy xem lịch tập nhé."
            result.update(applied=False, reply=f"{message} 🦫✨")
        else:
            try:
                if reply.skill == "workout_brief":
                    workouts, evaluations = progress.read_progress_snapshot(email)
                    schedule = deepcopy(planner.get_user_schedule(email))
                    text = workout_brief(schedule, workouts, evaluations, planner.get_catalog(), today)
                    result["reply"] = f"{text} 🦫✨"
                elif reply.skill == "weekly_review":
                    workouts, _ = progress.read_progress_snapshot(email)
                    schedule = deepcopy(planner.get_user_schedule(email))
                    result["reply"] = f"{weekly_review(schedule, workouts, today)} 🦫✨"
                else:
                    result.update(_preview_chat_action(email, token, reply, today))
            except (ActionError, WorkoutPlanError) as exc:
                result.update(applied=False, reply=f"{exc} 🦫✨")
            except (OSError, ValueError, HTTPException):
                logger.exception("Could not prepare Capybara plan for %s", user_history_key(email)[:16])
                result.update(applied=False, reply="Capy chưa đọc được lịch tập. Bạn thử lại nhé. 🦫✨")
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
            result = {"intent": "RESCHEDULE_DELOAD", "applied": False, "reply": "Capy đã bỏ bản xem trước. 🦫✨"}
            return _save_chat_reply(email, "Bỏ qua đề xuất", result)
        try:
            if _target_schedule(email, today, draft.next_week) != draft.original:
                _PENDING_PLANS.pop(token, None)
                raise HTTPException(409, "Lịch đã thay đổi từ khi xem trước. Hãy yêu cầu Capy tạo lại.")
            target_date = _monday(today) + timedelta(days=7) if draft.next_week else today
            weekly_action_storage.save_plan(email, draft.updated, target_date)
        except (OSError, ValueError) as exc:
            logger.exception("Could not save Capybara plan for %s", user_history_key(email)[:16])
            raise HTTPException(503, "Capy chưa lưu được lịch. Bạn có thể thử Áp dụng lại.") from exc
        if not draft.next_week:
            planner.USER_SCHEDULES[email] = draft.updated
            progress.clear_auto_applied_baselines(email)
        _PENDING_PLANS.pop(token, None)
        _REST_CONTEXT.pop(token, None)

    visible = next((change for change in draft.changes if change.get("status") != "paused"), None)
    details = None
    if visible:
        details = {"target_day": draft.params.to_day or visible["target_day"]}
        if visible.get("status") == "replaced":
            details.update(old_exercise=visible["old_exercise"]["name"], new_exercise=visible["new_exercise"]["name"])
    message = "Capy đã lưu lịch cho tuần sau." if draft.next_week else "Capy đã cập nhật lịch tập."
    return _save_chat_reply(email, "Áp dụng đề xuất", {
        "intent": "RESCHEDULE_DELOAD", "applied": True, "diff": {"changes": draft.changes},
        "action": draft.action, "params": draft.params, "action_result": details,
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
