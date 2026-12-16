"""Profile and Biometrics API Router."""

import logging
from fastapi import APIRouter, HTTPException, Request
from backend.schemas import BMICalculationRequest, BMICalculationResponse, ProfileSchema
from backend.routers.auth import load_users, resolve_request_user_email, sync_user_display_name
from backend.routers.planner import realign_schedule_with_profile
from src.profile import load_profile, quarantine_corrupt_profile, save_profile, validate_profile

logger = logging.getLogger("fitsense.profile")
router = APIRouter(prefix="/api/profile", tags=["Profile"])


def _safe_load_profile(email: str):
    try:
        return load_profile(email)
    except ValueError:
        logger.warning("Corrupt profile JSON encountered for %s; quarantining.", email)
        try:
            quarantine_corrupt_profile(email)
        except Exception:
            logger.exception("Failed quarantining corrupt profile for %s", email)
        return None


@router.post("/bmi", response_model=BMICalculationResponse)
def calculate_bmi(payload: BMICalculationRequest):
    height_m = payload.height_cm / 100.0
    bmi = payload.weight_kg / (height_m * height_m)
    
    # Healthy weight range (BMI 18.5 - 24.9)
    min_healthy = 18.5 * (height_m * height_m)
    max_healthy = 24.9 * (height_m * height_m)
    
    if bmi < 18.5:
        category = "Gầy / Cần tăng cơ"
        desc = "Chỉ số BMI dưới mức tiêu chuẩn. Khuyến nghị tập các bài Calisthenics xây dựng khối cơ và bổ sung dinh dưỡng giàu protein."
    elif bmi < 25.0:
        category = "Cân đối lý tưởng"
        desc = "Chỉ số BMI lý tưởng! Hãy duy trì phong độ với lịch rèn luyện Calisthenics toàn diện."
    elif bmi < 30.0:
        category = "Thừa cân / Cần đốt mỡ"
        desc = "Chỉ số BMI hơi cao. Khuyến nghị tập trung vào các bài Calisthenics nhịp độ cao (HIIT/Circuit) để tiêu hao năng lượng."
    else:
        category = "Béo phì / Cần kiểm soát"
        desc = "Khuyến nghị ưu tiên các bài tập an toàn cho khớp (tránh nhảy cao) và chế độ ăn thâm hụt calo lành mạnh."

    return BMICalculationResponse(
        bmi=round(bmi, 1),
        category=category,
        healthy_weight_min=round(min_healthy, 1),
        healthy_weight_max=round(max_healthy, 1),
        description=desc,
    )


@router.get("")
def get_profile(request: Request = None):
    email = resolve_request_user_email(request)
    if not email:
        return None
    profile = _safe_load_profile(email)
    if not profile:
        profile = {
            "name": "FitSense Athlete",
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
    return profile


@router.put("")
@router.post("")
def update_profile(payload: ProfileSchema, request: Request = None):
    auth_email = resolve_request_user_email(request)
    profile_data = payload.model_dump()
    email = auth_email or (str(profile_data.get("email") or "").strip().lower() or "guest")
    if not auth_email and email != "guest":
        if email in load_users():
            raise HTTPException(
                status_code=401,
                detail="Vui lòng đăng nhập để cập nhật hồ sơ của tài khoản này.",
            )
    existing = _safe_load_profile(email) if email != "guest" else None

    if isinstance(existing, dict):
        for field in ("avatar_url", "gender", "environment"):
            if field not in payload.model_fields_set and existing.get(field) is not None:
                profile_data[field] = existing[field]
    if profile_data.get("avatar_url") is None:
        profile_data.pop("avatar_url", None)
    if auth_email:
        profile_data["email"] = auth_email

    errors = validate_profile(profile_data)
    if errors:
        raise HTTPException(status_code=400, detail=" ".join(errors))

    try:
        save_profile(email, profile_data)
        if email != "guest" and profile_data.get("name"):
            sync_user_display_name(email, profile_data["name"])
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Không thể lưu hồ sơ: {str(exc)}")

    # Automatically align weekly plan with injury limits, equipment, and days_per_week
    schedule_changes = realign_schedule_with_profile(email, profile_data)
    message = "Cập nhật hồ sơ thể chất thành công!"
    if schedule_changes:
        day_adjustments = [
            c for c in schedule_changes
            if "Thêm buổi tập" in c or "Chuyển sang Ngày nghỉ" in c
        ]
        exercise_swaps = [c for c in schedule_changes if c not in day_adjustments]
        has_injury_swap = any("hạn chế" in c for c in exercise_swaps)
        has_equip_or_reopen = any(("dụng cụ" in c or "Mở lại" in c or "Bổ sung" in c) for c in exercise_swaps)
        if exercise_swaps and day_adjustments:
            message += (
                f" AI đã tự động điều chỉnh {len(exercise_swaps)} bài tập và cập nhật "
                f"{len(day_adjustments)} ngày sắp tới theo mục tiêu {profile_data.get('days_per_week')} ngày/tuần."
            )
        elif day_adjustments:
            message += (
                f" AI đã tự động đồng bộ {len(day_adjustments)} ngày sắp tới theo mục tiêu "
                f"{profile_data.get('days_per_week')} ngày tập/tuần (giữ nguyên các ngày đã qua)."
            )
        elif has_injury_swap and has_equip_or_reopen:
            message += f" AI đã tự động cập nhật {len(exercise_swaps)} bài tập theo hạn chế chấn thương và dụng cụ trong hồ sơ."
        elif has_injury_swap:
            message += f" AI đã tự động cập nhật {len(exercise_swaps)} bài tập trong kế hoạch tuần để bảo vệ bạn khỏi chấn thương."
        else:
            message += f" AI đã tự động cập nhật {len(exercise_swaps)} bài tập phù hợp với trang thiết bị mới trong hồ sơ."

    return {
        "success": True,
        "message": message,
        "profile": profile_data,
        "schedule_updated": bool(schedule_changes),
        "schedule_changes": schedule_changes,
    }
