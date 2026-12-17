"""Workout Progress, History, and Muscle Recovery Heatmap Router."""

from copy import deepcopy
from datetime import date, datetime, timedelta
from hashlib import sha256
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time
from typing import Any, Optional
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from backend.weekly_action_storage import synchronized_plan
from backend.schemas import EvaluationSubmitRequest
from src.adaptive_deload import (
    adjust_exercises_for_strategy,
    evaluate_post_workout,
    find_next_matching_session,
    scheduled_rest_dates,
)
from src.progress_analytics import (
    build_progress_analytics,
    compute_personal_records,
    compute_streak,
    last_qualified_workout_date,
    qualifies_for_streak,
)
from src.muscle_recovery import build_recovery_heatmap

logger = logging.getLogger("fitsense.progress")
router = APIRouter(prefix="/api/progress", tags=["Progress & Evaluation"])

RPE_DESCRIPTIONS = {
    1: "😌 Rất nhẹ (Gần như không thấy mệt)",
    2: "🙂 Nhẹ nhàng, hít thở rất thoải mái",
    3: "😊 Vừa phải (Bắt đầu làm nóng cơ thể)",
    4: "😉 Hơi thử thách nhẹ, còn rất nhiều sức",
    5: "😤 Vừa sức lý tưởng (Nhịp tập ổn định)",
    6: "😅 Khá mệt nhưng vẫn kiểm soát kỹ thuật tốt",
    7: "😓 Nặng (Cơ bắp bắt đầu mỏi rõ rệt)",
    8: "😫 Rất mệt (Cần tập trung cao độ, thở dốc)",
    9: "🥵 Cực kỳ nặng (Gần ngưỡng chịu đựng tối đa)",
    10: "🤯 Kiệt sức hoàn toàn (Không thể làm thêm 1 rep)",
}

DEFAULT_PERSONAL_RECORDS = {
    "Squat Thể dục": "Chưa ghi nhận",
    "Standard Push-up": "Chưa ghi nhận",
    "Plank Tĩnh": "Chưa ghi nhận",
    "Dips trên ghế": "Chưa ghi nhận",
}

PERSONAL_RECORDS: dict[str, str] = dict(DEFAULT_PERSONAL_RECORDS)

DEFAULT_WEEKLY_VOLUME = [
    {"week": "Tuần 1", "reps": 0, "minutes": 0},
    {"week": "Tuần 2", "reps": 0, "minutes": 0},
    {"week": "Tuần 3", "reps": 0, "minutes": 0},
    {"week": "Tuần 4", "reps": 0, "minutes": 0},
    {"week": "Tuần này", "reps": 0, "minutes": 0},
]

WEEKLY_VOLUME: list[dict[str, Any]] = [dict(x) for x in DEFAULT_WEEKLY_VOLUME]

EVALUATION_HISTORY: list[dict[str, Any]] = []

# Global workout events and history storage (starts empty for genuine user data)
WORKOUT_HISTORY: list[dict[str, Any]] = []

HAS_WORKED_OUT_TODAY = False
IS_DEMO_PROGRESS_LOADED = False
PROGRESS_STORE = Path(__file__).resolve().parents[2] / "data" / "private" / "api_progress"
DEMO_EMAIL = "demo@fitsense.vn"
_CURRENT_PROGRESS_EMAIL: Optional[str] = None
_REAL_WORKOUT_HISTORY = WORKOUT_HISTORY
_REAL_EVALUATION_HISTORY = EVALUATION_HISTORY

# Tracks original reps before auto_apply so re-evaluating the same session/exercise is idempotent
AUTO_APPLIED_BASELINES: dict[tuple[str, str], dict[tuple[int, int], Any]] = {}
_PROGRESS_LOCK = threading.RLock()


def _is_using_real_lists() -> bool:
    """Return False when unit tests monkeypatch WORKOUT_HISTORY or EVALUATION_HISTORY."""
    return WORKOUT_HISTORY is _REAL_WORKOUT_HISTORY and EVALUATION_HISTORY is _REAL_EVALUATION_HISTORY


def _progress_path(email: str) -> Path:
    digest = sha256(email.strip().lower().encode("utf-8")).hexdigest()
    return PROGRESS_STORE / f"{digest}.json"


def _next_sequential_id(prefix: str, records: list[dict[str, Any]]) -> str:
    existing_ids: set[str] = set()
    max_num = len(records)
    pattern = re.compile(rf"^{re.escape(prefix)}-(\d+)$")
    for row in records:
        if not isinstance(row, dict):
            continue
        rid = str(row.get("id") or "")
        if rid:
            existing_ids.add(rid)
            m = pattern.fullmatch(rid)
            if m:
                max_num = max(max_num, int(m.group(1)))
    candidate_num = max_num + 1
    while f"{prefix}-{candidate_num:02d}" in existing_ids:
        candidate_num += 1
    return f"{prefix}-{candidate_num:02d}"


def _serialize_baselines_for_user(email: str) -> dict[str, list[dict[str, Any]]]:
    norm = (email or "").strip().lower()
    if not norm:
        return {}
    out: dict[str, list[dict[str, Any]]] = {}
    for (u_email, apply_key), locs in AUTO_APPLIED_BASELINES.items():
        if u_email != norm or not isinstance(locs, dict):
            continue
        entries: list[dict[str, Any]] = []
        for (day_idx, ex_idx), original in locs.items():
            entries.append({
                "day_index": int(day_idx),
                "exercise_index": int(ex_idx),
                "original": deepcopy(original),
            })
        if entries:
            out[str(apply_key)] = entries
    return out


def _restore_baselines_for_user(email: str, raw: Any) -> None:
    norm = (email or "").strip().lower()
    if not norm or not isinstance(raw, dict):
        return
    for apply_key, entries in raw.items():
        if not isinstance(apply_key, str) or not isinstance(entries, list):
            continue
        restored: dict[tuple[int, int], Any] = {}
        for item in entries:
            if not isinstance(item, dict):
                continue
            try:
                loc = (int(item["day_index"]), int(item["exercise_index"]))
            except (KeyError, TypeError, ValueError):
                continue
            orig = item.get("original")
            if isinstance(orig, dict):
                restored[loc] = deepcopy(orig)
        if restored:
            AUTO_APPLIED_BASELINES[(norm, apply_key)] = restored


def _quarantine_corrupt_progress_file(path: Path) -> None:
    if not path.exists():
        return
    backup = path.with_name(f"{path.name}.corrupt.{int(time.time())}.bak")
    try:
        shutil.move(str(path), str(backup))
        logger.error("Quarantined corrupt progress file %s -> %s", path, backup)
    except OSError:
        logger.exception("Failed to quarantine corrupt progress file %s", path)


def _persist_user_progress(email: Optional[str] = None, *, allow_current: bool = True) -> None:
    """Atomically persist active user's workout & evaluation history to disk."""
    with _PROGRESS_LOCK:
        if not _is_using_real_lists():
            return
        fallback = _CURRENT_PROGRESS_EMAIL if allow_current else ""
        target = (email or fallback or "").strip().lower()
        if not target or target == "guest":
            return
        path = _progress_path(target)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
            ) as stream:
                tmp_path = Path(stream.name)
                json.dump(
                    {
                        "workout_history": WORKOUT_HISTORY,
                        "evaluation_history": EVALUATION_HISTORY,
                        "auto_applied_baselines": _serialize_baselines_for_user(target),
                    },
                    stream,
                    ensure_ascii=False,
                    indent=2,
                    allow_nan=False,
                )
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp_path, path)
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)


def clear_auto_applied_baselines(email: str) -> None:
    """Clear stored auto_apply baselines for a user after their schedule changes."""
    norm = (email or "").strip().lower()
    with _PROGRESS_LOCK:
        for key in [k for k in AUTO_APPLIED_BASELINES if k[0] == norm]:
            AUTO_APPLIED_BASELINES.pop(key, None)
        if not norm or norm == "guest" or not _is_using_real_lists():
            return
        path = _progress_path(norm)
        if not path.exists():
            return
        if norm == _CURRENT_PROGRESS_EMAIL:
            _persist_user_progress(norm, allow_current=False)
            return
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(payload, dict) or not payload.get("auto_applied_baselines"):
            return
        payload["auto_applied_baselines"] = {}
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
            ) as stream:
                tmp_path = Path(stream.name)
                json.dump(payload, stream, ensure_ascii=False, indent=2, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp_path, path)
        except OSError:
            logger.exception("Failed clearing persisted baselines for %s", norm)
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)


def reset_progress_state() -> None:
    """Reset in-memory progress/evaluation state to a clean empty user state."""
    global HAS_WORKED_OUT_TODAY, IS_DEMO_PROGRESS_LOADED, _CURRENT_PROGRESS_EMAIL
    with _PROGRESS_LOCK:
        WORKOUT_HISTORY.clear()
        EVALUATION_HISTORY.clear()
        AUTO_APPLIED_BASELINES.clear()
        PERSONAL_RECORDS.clear()
        PERSONAL_RECORDS.update(DEFAULT_PERSONAL_RECORDS)
        WEEKLY_VOLUME[:] = [dict(x) for x in DEFAULT_WEEKLY_VOLUME]
        HAS_WORKED_OUT_TODAY = False
        IS_DEMO_PROGRESS_LOADED = False
        _CURRENT_PROGRESS_EMAIL = None


def _read_progress_payload(email: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    norm = (email or "").strip().lower()
    if not norm or norm == "guest":
        return [], [], {}
    path = _progress_path(norm)
    if norm == DEMO_EMAIL and not path.exists():
        w, ev = _demo_progress_records()
        return w, ev, {}
    if not path.exists():
        return [], [], {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        _quarantine_corrupt_progress_file(path)
        return [], [], {}
    except OSError as exc:
        logger.exception("Failed reading progress file %s", path)
        raise HTTPException(status_code=500, detail="Không thể đọc dữ liệu tiến độ đã lưu.") from exc
    if not isinstance(payload, dict):
        _quarantine_corrupt_progress_file(path)
        return [], [], {}
    workouts = payload.get("workout_history")
    evaluations = payload.get("evaluation_history")
    baselines = payload.get("auto_applied_baselines")
    return (
        [row for row in workouts if isinstance(row, dict)] if isinstance(workouts, list) else [],
        [row for row in evaluations if isinstance(row, dict)] if isinstance(evaluations, list) else [],
        baselines if isinstance(baselines, dict) else {},
    )


def load_user_progress_state(email: str) -> None:
    """Load persisted progress state for `email`, isolating it from prior users."""
    global HAS_WORKED_OUT_TODAY, IS_DEMO_PROGRESS_LOADED, _CURRENT_PROGRESS_EMAIL
    with _PROGRESS_LOCK:
        norm = (email or "").strip().lower()
        if not _is_using_real_lists():
            _CURRENT_PROGRESS_EMAIL = norm or None
            return
        if not norm or norm == "guest":
            reset_progress_state()
            return
        if norm == DEMO_EMAIL and not _progress_path(DEMO_EMAIL).exists():
            seed_demo_progress_data()
            _CURRENT_PROGRESS_EMAIL = DEMO_EMAIL
            return

        reset_progress_state()
        _CURRENT_PROGRESS_EMAIL = norm
        workouts, evaluations, baselines = _read_progress_payload(norm)
        WORKOUT_HISTORY[:] = workouts
        EVALUATION_HISTORY[:] = evaluations
        _restore_baselines_for_user(norm, baselines)
        HAS_WORKED_OUT_TODAY = compute_streak(workouts)["has_worked_out_today"]
        if norm == DEMO_EMAIL:
            IS_DEMO_PROGRESS_LOADED = True
            PERSONAL_RECORDS.clear()
            PERSONAL_RECORDS.update(compute_personal_records(workouts))


def read_progress_snapshot(email: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Read one account's persisted progress without switching the shared router state."""
    workouts, evaluations, _ = _read_progress_payload(email)
    return workouts, evaluations


def _resolve_progress_lists_for_request(
    request: Request | None,
) -> tuple[Optional[str], list[dict[str, Any]], list[dict[str, Any]], bool]:
    """Resolve authenticated user and return isolated (email, workouts, evals, is_isolated_anon)."""
    with _PROGRESS_LOCK:
        email = sync_user_progress_for_request(request)
        if request is not None and email is None and _is_using_real_lists() and _CURRENT_PROGRESS_EMAIL is not None:
            return None, [], [], True
        return email, list(WORKOUT_HISTORY), list(EVALUATION_HISTORY), False


def ensure_user_progress_loaded(email: Optional[str]) -> Optional[str]:
    """Ensure WORKOUT_HISTORY/EVALUATION_HISTORY match `email` without clobbering mocked lists."""
    with _PROGRESS_LOCK:
        if not email or not isinstance(email, str):
            return None
        norm = email.strip().lower()
        if not norm or norm == "guest":
            return None
        if not _is_using_real_lists():
            return norm
        if norm != _CURRENT_PROGRESS_EMAIL:
            load_user_progress_state(norm)
        return norm


def sync_user_progress_for_request(request: Request | None) -> Optional[str]:
    """Resolve user for `request` and sync in-memory progress lists."""
    if request is None:
        return None
    from backend.routers.auth import resolve_request_user_email

    email = resolve_request_user_email(request)
    return ensure_user_progress_loaded(email)


def seed_demo_progress_data(force: bool = False) -> None:
    """Populate realistic pre-seeded workout & evaluation data exclusively for demo@fitsense.vn."""
    global HAS_WORKED_OUT_TODAY, IS_DEMO_PROGRESS_LOADED, _CURRENT_PROGRESS_EMAIL
    with _PROGRESS_LOCK:
        _CURRENT_PROGRESS_EMAIL = DEMO_EMAIL
        if IS_DEMO_PROGRESS_LOADED and not force:
            return
        AUTO_APPLIED_BASELINES.clear()
        PERSONAL_RECORDS.clear()
        PERSONAL_RECORDS.update({
            "Squat Thể dục": "45 Reps",
            "Standard Push-up": "36 Reps",
            "Plank Tĩnh": "75 Giây",
            "Dips trên ghế": "30 Reps",
        })
        WEEKLY_VOLUME[:] = [
            {"week": "Tuần 1", "reps": 120, "minutes": 45},
            {"week": "Tuần 2", "reps": 150, "minutes": 60},
            {"week": "Tuần 3", "reps": 180, "minutes": 75},
            {"week": "Tuần 4", "reps": 210, "minutes": 90},
            {"week": "Tuần này", "reps": 171, "minutes": 68},
        ]

        workouts, evaluations = _demo_progress_records()
        WORKOUT_HISTORY[:] = workouts
        EVALUATION_HISTORY[:] = evaluations
        HAS_WORKED_OUT_TODAY = True
        IS_DEMO_PROGRESS_LOADED = True


def _demo_progress_records():
    now_dt = datetime.now()
    today_date = date.today()
    now_ts = now_dt.strftime("%d/%m/%Y %H:%M")
    prev2_ts = (now_dt - timedelta(days=2)).strftime("%d/%m/%Y 18:20")

    evaluations = [
        {
            "id": "eval-02",
            "session_id": "w-04",
            "session_label": "Chủ Nhật: Giãn cơ & Khớp dẻo dai (2 bài)",
            "scope": "session",
            "timestamp": now_ts,
            "created_at": now_ts,
            "date": now_dt.strftime("%d/%m/%Y"),
            "completion_rate": 100.0,
            "rpe": 5,
            "rpe_description": "😤 Vừa sức lý tưởng (Nhịp tập ổn định)",
            "muscle_soreness": ["Lưng & Cột sống"],
            "soreness": ["Lưng & Cột sống"],
            "doms_severity": "normal",
            "doms_severity_label": "🟢 Bình thường (Căng cơ nhẹ, phục hồi nhanh)",
            "satisfaction": "very_satisfied",
            "satisfaction_label": "🌟 Rất hài lòng (Đúng kế hoạch, thể lực sung mãn)",
            "strategy": "overload",
            "recommendation": {
                "strategy": "overload",
                "title": "Khuyến nghị Tăng tiến Tải trọng (Progressive Overload +10%) 🔥",
                "action": "Xuất sắc! Buổi sau sẽ tự động tăng 2 reps/set hoặc gợi ý biến thể nâng cao để bứt phá giới hạn!",
                "badge": "badge-emerald",
                "multiplier": 1.10,
            },
            "streak_maintained": True,
            "recovery_items": [
                {
                    "target": "Lưng & Cột sống",
                    "rest_hours": 48,
                    "stretch_name": "Cat-Cow & Child's Pose (Tư thế đứa trẻ & Con mèo)",
                    "guide": "Quỳ gối hạ mông chạm gót chân, vươn dài hai tay ra phía trước thả lỏng toàn bộ sống lưng trong 45–60 giây.",
                }
            ],
            "hydration_advice": "Uống bổ sung ~350ml nước lọc hoặc oresol để bù dịch và chất điện giải đã mất.",
        },
        {
            "id": "eval-01",
            "session_id": "w-03",
            "session_label": "Thứ 6: Toàn thân & Sức bền tim mạch (2 bài)",
            "scope": "session",
            "timestamp": prev2_ts,
            "created_at": prev2_ts,
            "date": (now_dt - timedelta(days=2)).strftime("%d/%m/%Y"),
            "completion_rate": 85.7,
            "rpe": 8,
            "rpe_description": "😫 Rất mệt (Cần tập trung cao độ, thở dốc)",
            "muscle_soreness": ["Khớp gối", "Cổ tay"],
            "soreness": ["Khớp gối", "Cổ tay"],
            "doms_severity": "moderate",
            "doms_severity_label": "🟡 Vừa phải (Mỏi rõ rệt sau bài tập, cần nghỉ ngơi)",
            "satisfaction": "satisfied",
            "satisfaction_label": "👍 Hài lòng (Hoàn thành tốt các hiệp chính)",
            "strategy": "minor_deload",
            "recommendation": {
                "strategy": "minor_deload",
                "title": "Khuyến nghị Giảm nhẹ Củng cố Thể lực (-5%) 📉",
                "action": "Tự động tinh chỉnh nhẹ -5% số reps và tập trung chuẩn hóa kỹ thuật form trước khi tăng tải trở lại.",
                "badge": "badge-warning",
                "multiplier": 0.95,
            },
            "streak_maintained": True,
            "recovery_items": [
                {
                    "target": "Khớp gối",
                    "rest_hours": 48,
                    "stretch_name": "Calf & Hamstring Gentle Stretch (Thả lỏng bắp chân & gân kheo)",
                    "guide": "Ngồi duỗi thẳng chân, nghiêng nhẹ người về phía mũi chân không khóa cứng gối; chườm mát nếu thấy sưng nóng.",
                },
                {
                    "target": "Cổ tay",
                    "rest_hours": 24,
                    "stretch_name": "Wrist Flexor & Extensor Stretch (Giãn duỗi cổ tay)",
                    "guide": "Duỗi thẳng một tay về trước, dùng tay kia bẻ nhẹ các ngón tay ngược về sau rồi gập xuống dưới, 20 giây mỗi chiều.",
                },
            ],
            "hydration_advice": "Uống bổ sung ~400ml nước lọc hoặc oresol để bù dịch và chất điện giải đã mất.",
        },
    ]

    workouts = [
        {
            "id": "w-04",
            "session_name": "Chủ Nhật: Giãn cơ & Khớp dẻo dai (2 bài)",
            "focus": "Giãn cơ & Khớp dẻo dai (Active Recovery)",
            "exercise_id": "recovery_flow",
            "exercise_name": "Plank Tĩnh + Giãn cơ toàn thân",
            "actual_date": today_date.isoformat(),
            "timestamp": now_ts,
            "reps": 60,
            "duration_sec": 600,
            "calories": 55.0,
            "rpe": 5,
            "day": "Chủ Nhật",
            "notes": "Siết cơ bụng tốt, nhịp thở đều",
            "completion_rate": 100.0,
            "status": "completed",
            "exercises": [
                {
                    "id": "plank",
                    "name": "Plank Tĩnh (Core Stability)",
                    "reps": 60,
                    "target_reps": 60,
                    "duration_sec": 60,
                    "target_duration_sec": 60,
                    "is_timed": True,
                    "sets": 3,
                    "primary_muscle": "Bụng & Core",
                    "rpe": 5,
                    "completion_rate": 100.0,
                    "substitute": "Dead Bug",
                },
                {
                    "id": "stretch",
                    "name": "Giãn cơ toàn thân (Full Body Stretch)",
                    "reps": 60,
                    "target_reps": 60,
                    "duration_sec": 60,
                    "target_duration_sec": 60,
                    "is_timed": True,
                    "sets": 2,
                    "primary_muscle": "Toàn thân & Tim mạch",
                    "rpe": 5,
                    "completion_rate": 100.0,
                    "substitute": "Child Pose",
                },
            ],
        },
        {
            "id": "w-03",
            "session_name": "Thứ 6: Toàn thân & Sức bền tim mạch (2 bài)",
            "focus": "Toàn thân & Sức bền tim mạch (Fullbody Endurance)",
            "exercise_id": "fullbody_endurance",
            "exercise_name": "Jumping Jacks + Mountain Climbers",
            "actual_date": (today_date - timedelta(days=2)).isoformat(),
            "timestamp": (now_dt - timedelta(days=2)).strftime("%d/%m/%Y 18:00"),
            "reps": 70,
            "duration_sec": 720,
            "calories": 65.0,
            "rpe": 8,
            "day": "Thứ 6",
            "notes": "Hiệp 3 hơi mỏi vai và thở dốc, hoàn thành 70/75 reps",
            "completion_rate": 85.7,
            "status": "completed",
            "exercises": [
                {
                    "id": "jumping_jacks",
                    "name": "Jumping Jacks (Nhảy dang tay nhẹ)",
                    "reps": 40,
                    "target_reps": 40,
                    "duration_sec": 40,
                    "target_duration_sec": 40,
                    "is_timed": True,
                    "sets": 3,
                    "primary_muscle": "Toàn thân & Tim mạch",
                    "rpe": 7,
                    "completion_rate": 100.0,
                    "substitute": "Step Jacks",
                },
                {
                    "id": "mountain_climbers",
                    "name": "Mountain Climbers (Leo núi trên thảm)",
                    "reps": 30,
                    "target_reps": 35,
                    "sets": 3,
                    "primary_muscle": "Bụng & Core",
                    "rpe": 8,
                    "completion_rate": 85.7,
                    "substitute": "Plank Shoulder Tap",
                },
            ],
        },
        {
            "id": "w-02",
            "session_name": "Thứ 3: Thân dưới & Mông (3 bài)",
            "focus": "Thân dưới & Mông (Lower Body)",
            "exercise_id": "lower_body_flow",
            "exercise_name": "Squat Thể dục + Glute Bridge + Calf Raises",
            "actual_date": (today_date - timedelta(days=4)).isoformat(),
            "timestamp": (now_dt - timedelta(days=4)).strftime("%d/%m/%Y 19:15"),
            "reps": 115,
            "duration_sec": 960,
            "calories": 95.0,
            "rpe": None,
            "day": "Thứ 3",
            "notes": "Góc gối mở đều, đùi song song mặt sàn (Chờ khảo sát)",
            "completion_rate": 90.0,
            "status": "completed",
            "exercises": [
                {
                    "id": "squat",
                    "name": "Squat Thể dục (Bodyweight Squat)",
                    "reps": 45,
                    "target_reps": 50,
                    "sets": 4,
                    "primary_muscle": "Cơ đùi trước (Quads)",
                    "rpe": None,
                    "completion_rate": 90.0,
                    "substitute": "Wall Sit (Ngồi tựa tường)",
                },
                {
                    "id": "glute_bridge",
                    "name": "Glute Bridge (Nâng mông trên thảm)",
                    "reps": 40,
                    "target_reps": 40,
                    "sets": 3,
                    "primary_muscle": "Cơ mông (Glutes)",
                    "rpe": None,
                    "completion_rate": 100.0,
                    "substitute": "Single Leg Bridge",
                },
                {
                    "id": "calf_raises",
                    "name": "Calf Raises (Nhón bắp chân)",
                    "reps": 30,
                    "target_reps": 35,
                    "sets": 3,
                    "primary_muscle": "Bắp chân",
                    "rpe": None,
                    "completion_rate": 85.7,
                    "substitute": "Seated Calf Raise",
                },
            ],
        },
        {
            "id": "w-01",
            "session_name": "Thứ 2: Thân trên: Ngực & Tay sau (3 bài)",
            "focus": "Thân trên: Ngực & Tay sau (Push Focus)",
            "exercise_id": "push_focus_flow",
            "exercise_name": "Standard Push-up + Dips trên ghế + Plank Tĩnh",
            "actual_date": (today_date - timedelta(days=6)).isoformat(),
            "timestamp": (now_dt - timedelta(days=6)).strftime("%d/%m/%Y 18:30"),
            "reps": 96,
            "duration_sec": 840,
            "calories": 78.5,
            "rpe": None,
            "day": "Thứ 2",
            "notes": "Chuẩn form 3 bài đẩy, ngực và tay sau kích hoạt tốt (Chờ khảo sát)",
            "completion_rate": 100.0,
            "status": "completed",
            "exercises": [
                {
                    "id": "push_up",
                    "name": "Standard Push-up (Hít đất chuẩn)",
                    "reps": 36,
                    "target_reps": 36,
                    "sets": 3,
                    "primary_muscle": "Cơ ngực (Chest)",
                    "rpe": None,
                    "completion_rate": 100.0,
                    "substitute": "Knee Push-up",
                },
                {
                    "id": "bench_dip",
                    "name": "Dips trên ghế (Bench Dips)",
                    "reps": 30,
                    "target_reps": 30,
                    "sets": 3,
                    "primary_muscle": "Tay sau (Triceps)",
                    "rpe": None,
                    "completion_rate": 100.0,
                    "substitute": "Diamond Push-up",
                },
                {
                    "id": "plank",
                    "name": "Plank Tĩnh (Core Stability)",
                    "reps": 30,
                    "target_reps": 30,
                    "duration_sec": 30,
                    "target_duration_sec": 30,
                    "is_timed": True,
                    "sets": 3,
                    "primary_muscle": "Bụng & Core",
                    "rpe": None,
                    "completion_rate": 100.0,
                    "substitute": "Dead Bug",
                },
            ],
        },
    ]

    return workouts, evaluations


def record_workout(
    exercise_id: str,
    reps: int,
    duration_sec: int,
    rpe: Optional[int],
    notes: str = "",
    calories: float = 0.0,
    day: Optional[str] = None,
    completion_rate: Optional[float] = None,
    status: str = "completed",
    mode: Optional[str] = None,
    sets: Optional[list[dict[str, Any]]] = None,
    exercises: Optional[list[dict[str, Any]]] = None,
    record_id: Optional[str] = None,
    active_seconds: Optional[float] = None,
    email: Optional[str] = None,
    allow_current_fallback: bool = True,
) -> dict[str, Any]:
    global HAS_WORKED_OUT_TODAY

    from backend.routers.exercises import get_catalog
    from src.exercise_library import resolve_exercise
    catalog = get_catalog()
    ex = next((e for e in catalog if e["id"] == exercise_id), None) or resolve_exercise(exercise_id, catalog)
    ex_name = ex["name"] if ex else exercise_id

    comp_rate = completion_rate if completion_rate is not None else (
        100.0 if status == "completed" else 0.0
    )
    effective_duration = active_seconds if active_seconds is not None else duration_sec
    now_dt = datetime.now()

    with _PROGRESS_LOCK:
        norm_email = (email or "").strip().lower() if isinstance(email, str) else ""
        if norm_email and norm_email != "guest":
            resolved_email = ensure_user_progress_loaded(norm_email)
        else:
            resolved_email = None
            if not allow_current_fallback and _is_using_real_lists() and _CURRENT_PROGRESS_EMAIL is not None:
                return {
                    "id": record_id or "w-guest",
                    "exercise_id": exercise_id,
                    "exercise_name": ex_name,
                    "actual_date": date.today().isoformat(),
                    "completed_at": now_dt.isoformat(timespec="seconds"),
                    "timestamp": now_dt.strftime("%d/%m/%Y %H:%M"),
                    "reps": reps,
                    "duration_sec": duration_sec,
                    "calories": calories,
                    "rpe": rpe,
                    "day": day or "Hôm nay",
                    "notes": notes,
                    "completion_rate": comp_rate,
                    "status": status,
                    **({"active_seconds": active_seconds} if active_seconds is not None else {}),
                    **({"mode": mode} if mode is not None else {}),
                    **({"sets": sets} if sets is not None else {}),
                    **({"exercises": exercises} if exercises else {}),
                }

        if qualifies_for_streak(comp_rate, effective_duration, reps, status):
            HAS_WORKED_OUT_TODAY = True

        record = {
            "id": record_id or _next_sequential_id("w", WORKOUT_HISTORY),
            "exercise_id": exercise_id,
            "exercise_name": ex_name,
            "actual_date": date.today().isoformat(),
            "completed_at": now_dt.isoformat(timespec="seconds"),
            "timestamp": now_dt.strftime("%d/%m/%Y %H:%M"),
            "reps": reps,
            "duration_sec": duration_sec,
            "calories": calories,
            "rpe": rpe,
            "day": day or "Hôm nay",
            "notes": notes,
            "completion_rate": comp_rate,
            "status": status,
        }
        if active_seconds is not None:
            record["active_seconds"] = active_seconds
        if mode is not None:
            record["mode"] = mode
        if sets is not None:
            record["sets"] = sets
        if exercises:
            record["exercises"] = exercises
        WORKOUT_HISTORY.insert(0, record)
        _persist_user_progress(resolved_email, allow_current=allow_current_fallback)
        return record


@router.get("/history")
def get_history(request: Request = None):
    _, history_copy, _, _ = _resolve_progress_lists_for_request(request)
    return {
        "count": len(history_copy),
        "history": history_copy,
    }


@router.get("/analytics")
def get_analytics(timeframe: str = "week", request: Request = None):
    """SCRUM-21: Dynamic Pandas analytics by timeframe (week | month | all) for Plotly charts."""
    _, history_copy, _, _ = _resolve_progress_lists_for_request(request)
    return build_progress_analytics(history_copy, timeframe=timeframe)

def _compute_weekly_volume(
    history_snap: list[dict[str, Any]],
    reference_date: date | None = None,
) -> list[dict[str, Any]]:
    """Aggregate completed reps and active minutes across the last 5 calendar weeks."""
    today = reference_date or date.today()
    current_monday = today - timedelta(days=today.weekday())
    buckets = [
        {"week": "Tuần 1", "reps": 0, "minutes": 0},
        {"week": "Tuần 2", "reps": 0, "minutes": 0},
        {"week": "Tuần 3", "reps": 0, "minutes": 0},
        {"week": "Tuần 4", "reps": 0, "minutes": 0},
        {"week": "Tuần này", "reps": 0, "minutes": 0},
    ]
    earliest = current_monday - timedelta(days=28)
    for w in history_snap:
        if not isinstance(w, dict) or w.get("status") == "abandoned":
            continue
        try:
            d = date.fromisoformat(str(w.get("actual_date") or ""))
        except ValueError:
            continue
        if not (earliest <= d <= today):
            continue
        weeks_ago = (current_monday - (d - timedelta(days=d.weekday()))).days // 7
        bucket_idx = 4 - weeks_ago
        if 0 <= bucket_idx <= 4:
            buckets[bucket_idx]["reps"] += int(w.get("reps") or 0)
            buckets[bucket_idx]["minutes"] += round(float(w.get("duration_sec") or 0) / 60.0)
    return buckets


@router.get("/stats")
def get_stats(request: Request = None):
    schedule = None
    if request is not None:
        from backend.routers.auth import resolve_request_user_email
        from backend.routers.planner import get_user_schedule

        email = resolve_request_user_email(request) or "guest"
        schedule = get_user_schedule(email)

    with _PROGRESS_LOCK:
        req_email, history_snap, _, is_isolated_anon = _resolve_progress_lists_for_request(request)
        completed_snap = [w for w in history_snap if w.get("status", "completed") != "abandoned"]
        total_workouts = len(completed_snap)
        abandoned_workouts = len(history_snap) - total_workouts
        total_reps = sum(w.get("reps", 0) for w in completed_snap)
        total_calories = round(sum(w.get("calories", 0) for w in completed_snap), 1)
        total_duration_min = round(sum(w.get("duration_sec", 0) for w in completed_snap) / 60, 1)
        rpe_scores = [w.get("rpe", 7) for w in completed_snap if w.get("rpe", 7) is not None]
        avg_rpe = round(sum(rpe_scores) / len(rpe_scores), 1) if rpe_scores else 0.0

        streak = compute_streak(history_snap, weekly_schedule=schedule)

        rates = [
            workout.get("completion_rate")
            for workout in history_snap
            if _is_valid_completion_rate(workout.get("completion_rate"))
        ]
        avg_completion_rate = round(sum(rates) / len(rates), 1) if rates else 0.0
        use_demo_vol = (req_email == DEMO_EMAIL) and IS_DEMO_PROGRESS_LOADED and not is_isolated_anon
        weekly_vol = list(WEEKLY_VOLUME) if use_demo_vol else _compute_weekly_volume(completed_snap)

        return {
            "total_workouts": total_workouts,
            "abandoned_workouts": abandoned_workouts,
            "total_reps": total_reps,
            "total_calories": total_calories,
            "total_duration_min": total_duration_min,
            "average_rpe": avg_rpe,
            "average_completion_rate": avg_completion_rate,
            "invalid_completion_rate_records": len(history_snap) - len(rates),
            **streak,
            "personal_records": compute_personal_records(history_snap),
            "weekly_volume": weekly_vol,
        }


STRETCHING_RECOMMENDATIONS = {
    "Cơ đùi trước (Quads)": {
        "rest_hours": 48,
        "stretch_name": "Standing Quad Stretch (Giãn cơ đùi trước đứng)",
        "guide": "Đứng thẳng một chân, gập chân kia về sau và dùng tay giữ cổ chân kéo sát mông, giữ 30 giây mỗi bên.",
    },
    "Cơ mông (Glutes)": {
        "rest_hours": 48,
        "stretch_name": "Pigeon Pose / Figure-4 Stretch (Giãn mông chữ 4)",
        "guide": "Nằm ngửa hoặc ngồi gác mắt cá chân lên đùi đối diện, ôm đùi kéo nhẹ về phía ngực, giữ 30–45 giây.",
    },
    "Cơ ngực (Chest)": {
        "rest_hours": 48,
        "stretch_name": "Doorway Chest Stretch (Giãn ngực khung cửa)",
        "guide": "Đặt cẳng tay vuông góc vào mép cửa, bước nhẹ một chân lên trước và xoay người mở rộng lồng ngực 30 giây.",
    },
    "Lưng & Cột sống": {
        "rest_hours": 48,
        "stretch_name": "Cat-Cow & Child's Pose (Tư thế đứa trẻ & Con mèo)",
        "guide": "Quỳ gối hạ mông chạm gót chân, vươn dài hai tay ra phía trước thả lỏng toàn bộ sống lưng trong 45–60 giây.",
    },
    "Khớp gối": {
        "rest_hours": 48,
        "stretch_name": "Calf & Hamstring Gentle Stretch (Thả lỏng bắp chân & gân kheo)",
        "guide": "Ngồi duỗi thẳng chân, nghiêng nhẹ người về phía mũi chân không khóa cứng gối; chườm mát nếu thấy sưng nóng.",
    },
    "Cổ tay": {
        "rest_hours": 24,
        "stretch_name": "Wrist Flexor & Extensor Stretch (Giãn duỗi cổ tay)",
        "guide": "Duỗi thẳng một tay về trước, dùng tay kia bẻ nhẹ các ngón tay ngược về sau rồi gập xuống dưới, 20 giây mỗi chiều.",
    },
    "Khớp vai": {
        "rest_hours": 24,
        "stretch_name": "Cross-Body Shoulder & Pendulum Stretch (Giãn nhẹ khớp vai)",
        "guide": "Kéo ngang một tay trước ngực giữ 25 giây mỗi bên, kết hợp thả lỏng tay đung đưa nhẹ theo vòng tròn.",
    },
    "Cổ / Vai gáy": {
        "rest_hours": 24,
        "stretch_name": "Upper Trap & Gentle Neck Release (Thả lỏng cổ gáy)",
        "guide": "Ngồi thẳng lưng, nghiêng nhẹ đầu sang hai bên giữ 20 giây mỗi bên, tránh gập giật mạnh vùng cổ.",
    },
    "Cổ chân": {
        "rest_hours": 24,
        "stretch_name": "Gentle Ankle Circles & Calf Release (Xoay cổ chân & giãn nhẹ)",
        "guide": "Ngồi nhấc chân khỏi sàn, xoay chậm cổ chân theo hai chiều 10 vòng mỗi bên và tránh bật nhảy.",
    },
    "Không đau mỏi gì đặc biệt": {
        "rest_hours": 24,
        "stretch_name": "Full Body Light Shakeout (Thả lỏng toàn thân & Hít thở sâu)",
        "guide": "Đi bộ chậm 2–3 phút, xoay nhẹ các khớp chính và hít thở sâu bằng cơ hoành để hạ nhịp tim về trạng thái nghỉ.",
    },
}


@router.get("/evaluation-meta")
def get_evaluation_metadata():
    return {
        "rpe_descriptions": RPE_DESCRIPTIONS,
        "soreness_options": [
            "Cơ đùi trước (Quads)",
            "Cơ mông (Glutes)",
            "Cơ ngực (Chest)",
            "Lưng & Cột sống",
            "Khớp gối",
            "Cổ tay",
            "Khớp vai",
            "Cổ / Vai gáy",
            "Cổ chân",
            "Không đau mỏi gì đặc biệt",
        ],
        "doms_severity_options": {
            "normal": "🟢 Bình thường (Căng cơ nhẹ, phục hồi nhanh)",
            "moderate": "🟡 Vừa phải (Mỏi rõ rệt sau bài tập, cần nghỉ ngơi)",
            "intense": "🔴 Đau nhức (Căng cứng khó chịu, cần giãn cơ & chườm)",
        },
        "satisfaction_options": {
            "very_satisfied": "🌟 Rất hài lòng (Đúng kế hoạch, thể lực sung mãn)",
            "satisfied": "👍 Hài lòng (Hoàn thành tốt các hiệp chính)",
            "neutral": "😐 Bình thường (Đạt yêu cầu tối thiểu)",
            "unsatisfied": "⚡ Cần cải thiện (Đuối sức hoặc đứt quãng)",
        },
        "stretching_recommendations": STRETCHING_RECOMMENDATIONS,
    }


@router.get("/evaluations")
def get_evaluations(request: Request = None):
    _, _, evals_copy, _ = _resolve_progress_lists_for_request(request)
    return {
        "count": len(evals_copy),
        "evaluations": evals_copy,
    }


def _exercise_matches_evaluation(ex: dict[str, Any], payload: EvaluationSubmitRequest) -> bool:
    if payload.exercise_id and ex.get("id") == payload.exercise_id:
        return True
    if payload.exercise_name and ex.get("name") == payload.exercise_name:
        return True
    if payload.exercise_id and payload.exercise_id in (ex.get("id"), ex.get("name")):
        return True
    return False


def _is_valid_completion_rate(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value) and 0 <= value <= 100
    except OverflowError:
        return False


@router.post("/evaluate")
@synchronized_plan
def submit_evaluation(payload: EvaluationSubmitRequest, request: Request = None):
    with _PROGRESS_LOCK:
        return _submit_evaluation_locked(payload, request)


def _submit_evaluation_locked(payload: EvaluationSubmitRequest, request: Request = None):
    global HAS_WORKED_OUT_TODAY
    request_email, active_workouts, active_evaluations, is_isolated_anon = _resolve_progress_lists_for_request(request)
    if payload.session_id == "none":
        raise HTTPException(
            status_code=400,
            detail="Chưa có buổi tập nào để đánh giá. Hãy hoàn thành ít nhất một buổi tập trước khi gửi khảo sát!",
        )

    comp = float(payload.completion_rate)
    user_rpe = payload.rpe
    
    # Locate target workout if session_id provided to obtain duration and context
    target_w = next((w for w in active_workouts if w.get("id") == payload.session_id), None) if payload.session_id else None
    target_ex = None
    if target_w and payload.scope == "exercise" and payload.exercise_id:
        target_ex = next(
            (ex for ex in target_w.get("exercises", []) if ex.get("id") == payload.exercise_id),
            None,
        )

    if target_ex is not None:
        raw_completion_rate = target_ex.get("completion_rate")
    else:
        raw_completion_rate = target_w.get("completion_rate") if target_w else None
    raw_rate_valid = raw_completion_rate is None or _is_valid_completion_rate(raw_completion_rate)
    if raw_completion_rate is not None and raw_rate_valid:
        comp = float(raw_completion_rate)
    session_completion_rate = target_w.get("completion_rate") if target_w else None
    session_rate_valid = (
        session_completion_rate is None
        or _is_valid_completion_rate(session_completion_rate)
    )

    if target_w:
        recorded_duration = next(
            (
                target_w.get(field)
                for field in ("active_seconds", "duration_sec", "duration_seconds")
                if target_w.get(field) is not None
            ),
            None,
        )
        duration_sec = recorded_duration if recorded_duration is not None else payload.duration_sec
    else:
        duration_sec = (
            payload.active_seconds
            if payload.active_seconds is not None
            else payload.duration_sec
        )
    duration_sec = duration_sec or 0

    has_recorded_exercises = bool(
        target_w and isinstance(target_w.get("exercises"), list) and target_w["exercises"]
    )
    if payload.scope == "exercise":
        if target_ex is not None:
            source_exercises = [deepcopy(target_ex)]
        elif payload.exercise_id:
            from backend.routers.exercises import get_catalog

            catalog = get_catalog()
            source_exercises = [
                exercise for exercise in catalog
                if exercise.get("id") == payload.exercise_id
            ]
        else:
            source_exercises = []
    elif has_recorded_exercises:
        source_exercises = [
            deepcopy(exercise)
            for exercise in target_w["exercises"]
            if isinstance(exercise, dict)
        ]
    else:
        source_exercises = []
        exercise_ids = set()
        if payload.exercise_id:
            exercise_ids.add(payload.exercise_id)
        if target_w:
            if target_w.get("exercise_id"):
                exercise_ids.add(target_w["exercise_id"])
            for entry in target_w.get("sets", []):
                if isinstance(entry, dict) and entry.get("exercise_id"):
                    exercise_ids.add(entry["exercise_id"])
        if exercise_ids:
            from backend.routers.exercises import get_catalog

            catalog = get_catalog()
            source_exercises = [exercise for exercise in catalog if exercise.get("id") in exercise_ids]

    raw_completed_reps = (
        target_w.get("completed_reps", target_w.get("reps", 0))
        if target_w
        else 0
    )
    if isinstance(raw_completed_reps, str) and raw_completed_reps.isascii() and raw_completed_reps.isdigit():
        raw_completed_reps = int(raw_completed_reps)
    completed_reps = raw_completed_reps if type(raw_completed_reps) is int and raw_completed_reps > 0 else 0
    if target_w is None:
        completed_reps = 0
    workout_status = target_w.get("status") if target_w else "completed"
    if workout_status not in ("completed", "abandoned"):
        workout_status = "abandoned"
    streak_status = (
        workout_status
        if session_rate_valid
        else "abandoned"
    )

    email = request_email or "guest"
    current_schedule = []
    if payload.auto_apply or request is not None:
        from backend.routers.planner import get_user_schedule

        current_schedule = get_user_schedule(email)

    if current_schedule:
        source_ids = {
            str(exercise.get("id") or exercise.get("exercise_id"))
            for exercise in source_exercises
            if isinstance(exercise, dict)
            and (exercise.get("id") or exercise.get("exercise_id"))
        }
        if payload.exercise_id:
            source_ids.add(str(payload.exercise_id))
        if payload.scope != "exercise" and target_w:
            if not has_recorded_exercises and target_w.get("exercise_id"):
                source_ids.add(str(target_w["exercise_id"]))
            source_ids.update(
                str(entry["exercise_id"])
                for entry in target_w.get("sets", [])
                if isinstance(entry, dict) and entry.get("exercise_id")
            )
        unresolved_ids = source_ids - {
            str(exercise.get("id") or exercise.get("exercise_id"))
            for exercise in source_exercises
            if isinstance(exercise, dict)
            and (exercise.get("id") or exercise.get("exercise_id"))
        }
        for exercise_id in sorted(unresolved_ids):
            scheduled_exercise = next(
                (
                    exercise
                    for day_entry in current_schedule
                    if isinstance(day_entry, dict)
                    for exercise in day_entry.get("exercises", [])
                    if isinstance(exercise, dict)
                    and str(exercise.get("id") or exercise.get("exercise_id") or "")
                    == exercise_id
                ),
                None,
            )
            source_exercises.append(
                deepcopy(scheduled_exercise)
                if scheduled_exercise is not None
                else {"id": exercise_id}
            )

    source_date = date.today()
    if target_w:
        try:
            source_date = min(date.fromisoformat(str(target_w.get("actual_date", ""))), date.today())
        except ValueError:
            pass
    schedule_target = (
        find_next_matching_session(current_schedule, source_exercises, source_date)
        if payload.auto_apply and current_schedule and source_exercises
        else None
    )
    next_exercises = []
    if schedule_target is not None:
        day_index, exercise_indexes = schedule_target
        next_exercises = [
            deepcopy(current_schedule[day_index]["exercises"][index])
            for index in exercise_indexes
        ]

    streak_history = []
    for workout in active_workouts:
        try:
            workout_date = date.fromisoformat(str(workout.get("actual_date", "")))
        except (AttributeError, TypeError, ValueError):
            continue
        if workout_date < source_date:
            streak_history.append(workout)
    preceding_date = source_date - timedelta(days=1)
    last_qualified_date = last_qualified_workout_date(streak_history, preceding_date)
    rest_dates = scheduled_rest_dates(
        current_schedule,
        last_qualified_date + timedelta(days=1) if last_qualified_date else source_date,
        source_date,
    )
    streak_state = compute_streak(streak_history, preceding_date, current_schedule)
    post_workout = evaluate_post_workout(
        actual_volume=comp,
        planned_volume=100.0,
        rpe=user_rpe,
        active_minutes=duration_sec / 60,
        current_streak=streak_state["current_streak_days"],
        last_qualified_date=last_qualified_date,
        current_date=source_date,
        exercises=next_exercises,
        completed_reps=completed_reps,
        status=streak_status,
        scheduled_rest_days=rest_dates,
        streak_completion_ratio=(
            float(session_completion_rate) / 100
            if session_completion_rate is not None and session_rate_valid
            else 0.0
        ),
    )
    if (
        target_w is not None
        and source_date == date.today()
        and post_workout["streak_result"]["qualified"]
    ):
        HAS_WORKED_OUT_TODAY = True
    # Keep display copy here; the core helper owns all strategy thresholds.
    strategy_info = post_workout["strategy"]
    strategy = strategy_info["strategy"]
    rep_delta = strategy_info["rep_delta"]
    multiplier = strategy_info["multiplier"]
    if strategy == "deload":
        rec_title = "Khuyến nghị Giảm tải (Deload Strategy -15%) 📉"
        rec_action = "Tự động giảm 15% số reps (hoặc bớt 1 set) và tăng thời gian nghỉ giữa hiệp thêm 15 giây cho buổi kế tiếp để bảo vệ khớp!"
        rec_badge = "badge-advanced"
    elif strategy == "minor_deload":
        rec_title = "Khuyến nghị Giảm nhẹ Củng cố Thể lực (-5%) 📉"
        rec_action = "Tự động tinh chỉnh nhẹ -5% số reps và tập trung chuẩn hóa kỹ thuật form trước khi tăng tải trở lại."
        rec_badge = "badge-warning"
    elif strategy == "overload":
        rec_title = "Khuyến nghị Tăng tiến Tải trọng (Progressive Overload +10%) 🔥"
        rec_action = "Xuất sắc! Buổi sau sẽ tự động tăng 2 reps/set hoặc gợi ý biến thể nâng cao để bứt phá giới hạn!"
        rec_badge = "badge-emerald"
    else:
        rec_title = "Khuyến nghị Giữ nguyên Nhịp độ (Optimal Maintenance) 😊"
        rec_action = "Hiệu suất cân bằng tuyệt vời! Duy trì khối lượng và nhịp tập hiện tại để xây dựng nền tảng bền vững cho chu kỳ tuần tới!"
        rec_badge = "badge-intermediate"

    # Lời khuyên phục hồi giãn cơ & bù nước (Yêu cầu 69)
    recovery_items = []
    soreness_targets = payload.soreness if payload.soreness else ["Không đau mỏi gì đặc biệt"]
    for s in soreness_targets:
        rec_info = STRETCHING_RECOMMENDATIONS.get(s, STRETCHING_RECOMMENDATIONS["Không đau mỏi gì đặc biệt"])
        recovery_items.append({
            "target": s,
            "rest_hours": rec_info["rest_hours"],
            "stretch_name": rec_info["stretch_name"],
            "guide": rec_info["guide"],
        })

    minutes = max(10, duration_sec // 60)
    hydration_ml = min(800, max(300, round(minutes * 18 / 50) * 50))
    hydration_advice = f"Uống từng ngụm nhỏ khoảng {hydration_ml}ml nước lọc hoặc bù điện giải trong 30 phút sau khi tập."

    resolved_active_seconds = (
        target_w.get("active_seconds")
        if target_w
        else payload.active_seconds
    )
    eval_record = {
        "id": _next_sequential_id("eval", active_evaluations if is_isolated_anon else EVALUATION_HISTORY),
        "session_id": payload.session_id,
        "session_label": payload.session_label or "Buổi tập vừa thực hiện",
        "scope": payload.scope or "session",
        "exercise_id": payload.exercise_id,
        "exercise_name": payload.exercise_name,
        "completion_rate": comp,
        "rpe": user_rpe,
        "rpe_desc": RPE_DESCRIPTIONS.get(user_rpe, ""),
        "soreness": payload.soreness,
        "doms_severity": payload.doms_severity or "moderate",
        "satisfaction": payload.satisfaction or "satisfied",
        "duration_sec": duration_sec,
        **({"active_seconds": resolved_active_seconds} if resolved_active_seconds is not None else {}),
        "note": payload.note,
        "auto_apply": payload.auto_apply,
        "recommendation": {
            "strategy": strategy,
            "title": rec_title,
            "action": rec_action,
            "badge": rec_badge,
            "multiplier": multiplier,
        },
        "recovery_items": recovery_items,
        "hydration_ml": hydration_ml,
        "hydration_advice": hydration_advice,
        "evaluated_at": datetime.now().isoformat(timespec="seconds"),
        "created_at": datetime.now().strftime("%d/%m/%Y %H:%M"),
    }

    # Update existing workout in WORKOUT_HISTORY if matched by session_id
    if target_w and not is_isolated_anon:
        if payload.scope == "exercise" and payload.exercise_id and "exercises" in target_w:
            target_ex = next((e for e in target_w["exercises"] if e.get("id") == payload.exercise_id), None)
            if target_ex:
                target_ex["rpe"] = user_rpe
                substitute = target_ex.get("substitute") or "biến thể nhẹ hơn"
                if strategy in ("deload", "minor_deload"):
                    eval_record["recommendation"]["title"] = f"Khuyến nghị Tối ưu Động tác ({target_ex['name']}) 🔄"
                    eval_record["recommendation"]["action"] = (
                        f"Phát hiện động tác có tải trọng cao hoặc mỏi rõ rệt (RPE {user_rpe}/10). "
                        f"Buổi tới AI đề xuất chuyển sang biến thể nhẹ hơn: {substitute} để phục hồi khớp & bảo vệ cơ!"
                    )
                    eval_record["recommendation"]["badge"] = "badge-warning"
                    eval_record["recommendation"]["substitute"] = substitute
                elif strategy == "overload":
                    eval_record["recommendation"]["title"] = f"Khuyến nghị Tăng tiến Động tác ({target_ex['name']}) 🔥"
                    eval_record["recommendation"]["action"] = (
                        f"Xuất sắc! Bạn làm chủ kỹ thuật {target_ex['name']} hoàn hảo (RPE {user_rpe}/10). "
                        f"Buổi sau đề xuất tăng 2 reps/set hoặc thử thách biến thể nâng cao để bứt phá!"
                    )
                    eval_record["recommendation"]["badge"] = "badge-emerald"
        else:
            target_w["rpe"] = user_rpe
            if payload.note:
                target_w["notes"] = payload.note
        target_idx = next((idx for idx, w in enumerate(WORKOUT_HISTORY) if w.get("id") == target_w.get("id")), None)
        if target_idx is not None:
            WORKOUT_HISTORY[target_idx] = target_w
    elif (
        not is_isolated_anon
        and payload.session_id != "none"
        and completed_reps > 0
        and (comp > 0 or duration_sec >= 600)
    ):
        fallback_exercise_id = payload.exercise_id or "push_up"
        record_workout(
            exercise_id=fallback_exercise_id,
            reps=completed_reps,
            duration_sec=duration_sec,
            rpe=user_rpe,
            notes=payload.note or f"Đánh giá hoàn thành {comp}% (RPE {user_rpe}/10)",
            calories=45.0 if duration_sec else 0.0,
            day=payload.session_label or "Buổi tập vừa thực hiện",
            completion_rate=comp,
            status="completed",
            record_id=payload.session_id or None,
            email=request_email,
            allow_current_fallback=(request is None),
        )

    if not is_isolated_anon:
        EVALUATION_HISTORY.insert(0, eval_record)
        _persist_user_progress(request_email, allow_current=(request is None))

    # Adaptive AI schedule adjustment if user selected auto_apply and has valid workout context
    has_valid_workout_context = payload.session_id != "none" and (target_w is not None or comp > 0)
    if payload.auto_apply and has_valid_workout_context and not is_isolated_anon:
        from backend.routers import planner as planner_mod
        from backend.routers.planner import _sync_action_plan

        schedule = deepcopy(current_schedule)
        if schedule:
            base_session_key = payload.session_id or "__adhoc__"
            apply_key = (
                f"{base_session_key}:{payload.exercise_id}"
                if payload.scope == "exercise" and payload.exercise_id
                else base_session_key
            )
            baseline = AUTO_APPLIED_BASELINES.get((email, apply_key))

            if strategy == "maintenance":
                if baseline:
                    for (day_index, exercise_index), original in baseline.items():
                        if not 0 <= day_index < len(schedule):
                            continue
                        day_entry = schedule[day_index]
                        exercises = day_entry.get("exercises", [])
                        if (
                            day_entry.get("is_rest")
                            or day_entry.get("workout_status") == "completed"
                            or day_entry.get("is_completed")
                            or not 0 <= exercise_index < len(exercises)
                            or exercises[exercise_index].get("paused")
                        ):
                            continue
                        for field in (
                            "reps",
                            "target_reps",
                            "duration_sec",
                            "hold_sec",
                            "hold_seconds",
                            "weight_kg",
                            "rest_sec",
                            "rest_seconds",
                        ):
                            if field in original:
                                exercises[exercise_index][field] = deepcopy(original[field])
                            else:
                                exercises[exercise_index].pop(field, None)
            else:
                if baseline is None and schedule_target is not None:
                    day_index, exercise_indexes = schedule_target
                    baseline = {
                        (day_index, exercise_index): deepcopy(schedule[day_index]["exercises"][exercise_index])
                        for exercise_index in exercise_indexes
                    }

                if baseline:
                    valid_locations = []
                    originals = []
                    for (day_index, exercise_index), original in baseline.items():
                        if not 0 <= day_index < len(schedule):
                            continue
                        day_entry = schedule[day_index]
                        exercises = day_entry.get("exercises", [])
                        if (
                            day_entry.get("is_rest")
                            or day_entry.get("workout_status") == "completed"
                            or day_entry.get("is_completed")
                            or not 0 <= exercise_index < len(exercises)
                            or exercises[exercise_index].get("paused")
                        ):
                            continue
                        valid_locations.append((day_index, exercise_index))
                        originals.append(deepcopy(original))

                    adjusted = adjust_exercises_for_strategy(
                        originals,
                        strategy,
                        multiplier,
                        rep_delta,
                    )
                    for (day_index, exercise_index), exercise in zip(valid_locations, adjusted):
                        schedule[day_index]["exercises"][exercise_index] = exercise
                    if valid_locations:
                        AUTO_APPLIED_BASELINES[(email, apply_key)] = baseline
                        _persist_user_progress(request_email, allow_current=(request is None))

            if schedule != current_schedule:
                _sync_action_plan(email, schedule)
                planner_mod.USER_SCHEDULES[email] = schedule
                current_schedule[:] = schedule
    
    return {
        "success": True,
        "message": "🎉 Đã ghi nhận phản hồi vào hồ sơ thể lực thành công!",
        "evaluation": eval_record,
    }


@router.get("/heatmap")
def get_recovery_heatmap(theme: str = "dark", request: Request = None):
    """SCRUM-26: Returns physiological muscle recovery matrix (48h large / 24h small) and anatomical SVG."""
    from backend.routers.exercises import get_catalog
    from src.profile import load_profile

    safe_theme = "light" if str(theme).lower() == "light" else "dark"
    email, history_snap, evals_snap, _ = _resolve_progress_lists_for_request(request)
    restrictions: list[str] = []
    if email and email != "guest":
        try:
            profile = load_profile(email) or {}
            raw_restrictions = profile.get("restrictions")
            if isinstance(raw_restrictions, list):
                restrictions = raw_restrictions
        except Exception:
            restrictions = []
    return build_recovery_heatmap(
        history_snap,
        evals_snap,
        catalog=get_catalog(),
        theme=safe_theme,
        restrictions=restrictions,
    )