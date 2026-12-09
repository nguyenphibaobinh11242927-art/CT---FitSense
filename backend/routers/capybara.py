"""Capybara Workout Mascot Companion Router."""

import logging
import random
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field, StringConstraints, computed_field

from backend import weekly_action_storage
from backend.routers import planner, progress
from backend.routers.auth import resolve_authenticated_session
from src.capybara_actions import ActionError, apply_instant_deload, move_workout_day, swap_exercise_for_injury
from src.capybara_agent import CapybaraReply, respond_to_message
from src.capybara_history import (
    append_chat_exchange,
    clear_chat_history,
    load_chat_history,
    normalize_user_email,
    save_chat_history,
    user_history_key,
)
from src.capybara_widget import CAPY_SVG_HAPPY, CAPY_SVG_SAD
from backend.routers import progress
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
    if request is not None:
        progress.sync_user_progress_for_request(request)
    worked_out = compute_streak(progress.WORKOUT_HISTORY)["has_worked_out_today"]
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

    @computed_field
    @property
    def action_required(self) -> bool:
        return self.action is not None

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


def _apply_chat_action(email: str, reply: CapybaraReply, today: date) -> dict[str, Any]:
    params = reply.params
    with weekly_action_storage.PLAN_LOCK:
        try:
            schedule = planner.get_user_schedule(email)
            if reply.action == "swap_exercise_for_injury":
                equipment, limits = planner_profile_filters(load_profile(email) or {})
                updated, changes = swap_exercise_for_injury(
                    schedule, params.joint, planner.get_catalog(), today.weekday(), equipment, limits
                )
            elif reply.action == "move_workout_day":
                updated, changes = move_workout_day(schedule, params.from_day, params.to_day)
            elif reply.action == "apply_instant_deload":
                updated, changes = apply_instant_deload(schedule, today.weekday(), params.percentage)
            else:
                raise ActionError("Capybara chưa hỗ trợ thao tác này.")

            if changes:
                weekly_action_storage.save_plan(email, updated, today)
                planner.USER_SCHEDULES[email] = updated
                progress.clear_auto_applied_baselines(email)
        except (ActionError, WorkoutPlanError) as exc:
            return {"applied": False, "reply": f"{exc} 🦫✨"}
        except (OSError, ValueError, HTTPException):
            logger.exception("Could not update Capybara schedule for %s", user_history_key(email)[:16])
            return {"applied": False, "reply": "Capy chưa lưu được lịch tập. Bạn thử lại nhé. 🦫✨"}

    if not changes:
        return {"applied": False, "reply": "Lịch tập chưa có thay đổi nào. 🦫✨"}

    visible_change = next((change for change in changes if change.get("status") != "paused"), None)
    details = None
    if visible_change:
        details = {"target_day": params.to_day or visible_change["target_day"]}
        if visible_change.get("status") == "replaced":
            details["old_exercise"] = visible_change["old_exercise"]["name"]
            details["new_exercise"] = visible_change["new_exercise"]["name"]

    paused = sum(change.get("status") == "paused" for change in changes)
    message = "Capy đã cập nhật lịch tập."
    if paused:
        message += f" Có {paused} bài tập được tạm ngừng vì chưa tìm được bài thay phù hợp."
    return {
        "applied": True,
        "diff": {"changes": changes},
        "action_result": details,
        "reply": f"{message} 🦫✨",
    }


@router.post("/chat", response_model=CapybaraChatResponse)
def chat_with_capybara(
    payload: CapybaraChatRequest,
    request: Request,
    x_fitsense_user: Annotated[str | None, Header(alias="X-FitSense-User")] = None,
) -> CapybaraChatResponse:
    email = _resolve_client_user(request, expected_user=x_fitsense_user, require_auth=False)
    today = date.today()
    reply = respond_to_message(payload.message, today=today)
    result = reply.model_dump()
    if reply.action:
        if email:
            result.update(_apply_chat_action(email, reply, today))
        else:
            result.update(applied=False, reply="Bạn đăng nhập để Capy cập nhật lịch tập nhé. 🦫✨")
    persisted = False
    persistence_error: str | None = None

    if email:
        try:
            append_chat_exchange(email, payload.message, result)
            persisted = True
        except OSError:
            logger.exception(
                "Failed to persist Capybara chat exchange for user %s",
                user_history_key(email)[:16],
            )
            persistence_error = (
                "Không thể lưu lịch sử trò chuyện lên máy chủ. "
                "Dữ liệu hiện chỉ được lưu cục bộ trên trình duyệt này."
            )

    return CapybaraChatResponse(
        **result,
        persisted=persisted,
        persistence_error=persistence_error,
    )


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
